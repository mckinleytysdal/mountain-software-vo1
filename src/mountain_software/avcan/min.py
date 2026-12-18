"""Mountain Information Network (MIN): public field reports near our regions.

Analogy: MIN is the hut logbook for the whole range. We read the pages for our
three valleys only, note who wrote each entry (their public handle), when they
were out, when they wrote it up, where, and the wind-related boxes they ticked.
We never copy their photos or their free text; the raw response stays in
git-ignored ``data/raw/min/`` for later label review (P3-02).

Two times, kept apart: ``observed_utc`` is when the person was out (the API's
``datetime``), ``published_utc`` is when the report was submitted
(``submissionDatetime``). A report written up three days later still
describes the day it was observed.

The list endpoint accepts at most 31 days per request and pages its results,
so a long range is split into 31-day windows, each read page by page. Only
submissions inside a region's bounding box (route and summit-grid points)
plus 10 km are kept; for those, the detail endpoint gives the published time
and the observation fields.
"""

from __future__ import annotations

import json
import math
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from ..health.sources import logged_run
from .client import AvcanError, Fetch
from .forecasts import to_utc_z

SOURCE_ID = "avcan_min"
METHOD_VERSION = "min-ingest-v1"
LIST_URL = "https://api.avalanche.ca/min/en/submissions"
PUBLIC_URL = "https://avalanche.ca/mountain-information-network/submissions/{id}"
DEFAULT_RAW_DIR = Path("data/raw/min")
MAX_WINDOW_DAYS = 31
PAGE_SIZE = 200
PAD_KM = 10.0

# Observation fields that say something about wind. Everything else (free
# text comments, photos, ride quality ...) stays in the raw file only.
WIND_FIELDS = {
    "quick": ("weather", "snowConditions", "climbingWindConditions"),
    "weather": ("windSpeed", "windDirection", "blowingSnow"),
    "avalanche": ("windExposure", "startZoneAspect"),
    "snowpack": ("siteAspect", "surfaceConditions"),
}


def date_windows(since: date, until: date, max_days: int = MAX_WINDOW_DAYS) -> list[tuple[date, date]]:
    """Inclusive (start, end) windows of at most ``max_days`` days covering since..until."""
    if until < since:
        raise ValueError(f"until {until} is before since {since}")
    out, start = [], since
    while start <= until:
        end = min(start + timedelta(days=max_days - 1), until)
        out.append((start, end))
        start = end + timedelta(days=1)
    return out


Box = tuple[float, float, float, float]  # south, north, west, east


def region_boxes(conn: sqlite3.Connection, pad_km: float = PAD_KM) -> dict[str, Box]:
    """Per region: bounding box of its route points and summit-grid points, grown by ``pad_km``."""
    rows = conn.execute(
        """SELECT region_id, MIN(lat), MAX(lat), MIN(lon), MAX(lon) FROM (
               SELECT r.region_id, p.lat, p.lon FROM route_points p JOIN routes r USING (route_id)
               UNION ALL
               SELECT k.region_id, pp.lat, pp.lon FROM peak_points pp JOIN peaks k USING (peak_id))
           GROUP BY region_id ORDER BY region_id"""
    ).fetchall()
    out = {}
    for region_id, s, n, w, e in rows:
        dlat = pad_km / 111.195
        dlon = pad_km / (111.195 * math.cos(math.radians((s + n) / 2)))
        out[region_id] = (s - dlat, n + dlat, w - dlon, e + dlon)
    return out


def region_for(lat: float, lon: float, boxes: dict[str, Box]) -> str | None:
    for region_id, (s, n, w, e) in sorted(boxes.items()):
        if s <= lat <= n and w <= lon <= e:
            return region_id
    return None


def wind_fields(observations: dict) -> dict[str, Any]:
    """The whitelisted wind-related fields, as {"quick.weather": [...], ...}. Missing ones are left out."""
    out = {}
    for obs_type, names in WIND_FIELDS.items():
        ob = (observations or {}).get(obs_type)
        if not isinstance(ob, dict):
            continue
        for name in names:
            if ob.get(name) not in (None, "", []):
                out[f"{obs_type}.{name}"] = ob[name]
    return out


@dataclass(frozen=True)
class Submission:
    submission_id: str
    observed_utc: str
    published_utc: str | None
    lat: float
    lon: float
    region_id: str
    title: str
    url: str
    author: str | None
    obs_types: list[str]
    wind: dict
    image_count: int


def parse_submission(item: dict, detail: dict | None, region_id: str) -> Submission:
    """Combine a list item and its detail into the fields we store (no free text, no photo links)."""
    sid = item.get("id") or (detail or {}).get("submissionID")
    loc = item.get("location") or {}
    if not sid or loc.get("latitude") is None or loc.get("longitude") is None:
        raise ValueError(f"submission without id or location: {str(item)[:120]}")
    detail = detail or {}
    counts = item.get("observations") or {}
    obs_types = sorted(k for k, v in counts.items() if v) if counts else sorted((detail.get("observations") or {}).keys())
    published = detail.get("submissionDatetime")
    return Submission(
        submission_id=sid,
        observed_utc=to_utc_z(item.get("datetime") or detail.get("datetime")),
        published_utc=to_utc_z(published) if published else None,
        lat=float(loc["latitude"]),
        lon=float(loc["longitude"]),
        region_id=region_id,
        title=(item.get("title") or "").strip()[:120],
        url=PUBLIC_URL.format(id=sid),
        author=item.get("username") or detail.get("username"),
        obs_types=obs_types,
        wind=wind_fields(detail.get("observations") or {}),
        image_count=int(item.get("imageCount") or detail.get("imageCount") or 0),
    )


def store_submissions(conn: sqlite3.Connection, subs: list[tuple[Submission, str]], fetched_utc: str) -> int:
    """Upsert on submission_id. ``subs`` pairs each submission with its raw detail path."""
    with conn:
        conn.executemany(
            """INSERT INTO min_submissions (submission_id, observed_utc, published_utc, lat, lon, region_id, title, url,
                   author, obs_types, wind_json, image_count, raw_path, fetched_utc, method_version)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(submission_id) DO UPDATE SET observed_utc = excluded.observed_utc,
                   published_utc = excluded.published_utc, lat = excluded.lat, lon = excluded.lon,
                   region_id = excluded.region_id, title = excluded.title, url = excluded.url,
                   author = excluded.author, obs_types = excluded.obs_types, wind_json = excluded.wind_json,
                   image_count = excluded.image_count, raw_path = excluded.raw_path,
                   fetched_utc = excluded.fetched_utc, method_version = excluded.method_version""",
            [(s.submission_id, s.observed_utc, s.published_utc, s.lat, s.lon, s.region_id, s.title, s.url, s.author,
              ",".join(s.obs_types), json.dumps(s.wind, sort_keys=True), s.image_count, raw, fetched_utc, METHOD_VERSION)
             for s, raw in subs],
        )
    return len(subs)


@dataclass
class Report:
    rows_written: int = 0
    requests: int = 0
    windows: int = 0
    seen: int = 0
    kept: int = 0
    details_fetched: int = 0
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _get(fetch: Fetch, url: str, raw_path: Path, report: Report) -> Any:
    body = fetch(url)
    report.requests += 1
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    raw_path.write_bytes(body)
    try:
        return json.loads(body)
    except json.JSONDecodeError as exc:
        raise AvcanError(f"{url}: response is not JSON ({exc}); raw body kept at {raw_path}") from exc


def list_window(fetch: Fetch, start: date, end: date, raw_dir: Path, stamp: str, report: Report) -> list[dict]:
    """Every submission in one window, page by page."""
    items, page = [], 1
    while True:
        url = f"{LIST_URL}?fromdate={start.isoformat()}&todate={end.isoformat()}&pagesize={PAGE_SIZE}&page={page}"
        data = _get(fetch, url, raw_dir / f"list_{start.isoformat()}_{end.isoformat()}_p{page}_{stamp}.json", report)
        block = (data or {}).get("items") or {}
        items += block.get("data") or []
        if page >= int(data.get("totalPages") or 0):
            return items
        page += 1


def collect(
    conn: sqlite3.Connection,
    fetch: Fetch,
    since: date,
    until: date,
    raw_dir: Path = DEFAULT_RAW_DIR,
    now: datetime | None = None,
    refresh: bool = False,
    report: Report | None = None,
    log_run: bool = True,
) -> Report:
    """Store MIN submissions observed between ``since`` and ``until`` inside our regions.

    Details are fetched only for kept submissions that are not stored yet
    (or all kept ones with ``refresh``), so a rerun makes no extra detail
    requests and adds no rows. Writes one ``source_runs`` row unless
    ``log_run`` is False.
    """
    report = report if report is not None else Report()
    if not log_run:
        return _collect(conn, fetch, since, until, raw_dir, now, refresh, report)
    with logged_run(conn, SOURCE_ID, f"avcan min {since.isoformat()}..{until.isoformat()}") as run:
        _collect(conn, fetch, since, until, raw_dir, now, refresh, run.track(report))
    return report


def _collect(conn, fetch, since, until, raw_dir, now, refresh, report: Report) -> Report:
    now = now or datetime.now(UTC)
    stamp = now.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    fetched = now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    boxes = region_boxes(conn)
    if not boxes:
        report.notes.append("no routes or summit grids loaded: nothing to match reports to (run mountain routes load)")
        return report
    stored = {r[0] for r in conn.execute("SELECT submission_id FROM min_submissions")}
    for start, end in date_windows(since, until):
        report.windows += 1
        kept: list[tuple[Submission, str]] = []
        for item in list_window(fetch, start, end, raw_dir, stamp, report):
            report.seen += 1
            loc = item.get("location") or {}
            if loc.get("latitude") is None or loc.get("longitude") is None:
                continue
            region_id = region_for(float(loc["latitude"]), float(loc["longitude"]), boxes)
            if region_id is None:
                continue
            report.kept += 1
            sid = item["id"]
            raw_path = raw_dir / f"submission_{sid}.json"
            if sid in stored and not refresh:
                continue
            detail = _get(fetch, f"{LIST_URL}/{sid}", raw_path, report)
            report.details_fetched += 1
            kept.append((parse_submission(item, detail, region_id), str(raw_path)))
        report.rows_written += store_submissions(conn, kept, fetched)
        stored |= {s.submission_id for s, _ in kept}
    return report
