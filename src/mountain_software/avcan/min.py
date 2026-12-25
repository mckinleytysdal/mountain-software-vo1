"""Mountain Information Network (MIN): public field reports near our regions.

Analogy: MIN is the hut logbook for the whole range. We read the pages for our
three valleys only, note who wrote each entry (their public handle), when they
were out, when they wrote it up, where, and the wind-related boxes they ticked.
We never copy their photos or their free text; the raw response stays in
git-ignored ``data/raw/min/`` for later label review (P3-02).

Two times, kept apart: ``observed_utc`` is when the person was out (the API's
``datetime``), ``published_utc`` is when the report was submitted
(``submissionDatetime``). A report written up three days later still
describes the day it was observed. Since 2026-10-22 (data schema 3) people give
only the day they were out, not the time.

The endpoint accepts at most 31 days per request, so a long range is split into
31-day windows. One request returns every report of the window with all its
fields, for old winters too. Only submissions inside a region's bounding box
(route and summit-grid points) plus 10 km are kept.

The older ``/min/en/submissions`` list still answers, but holds almost nothing
since 2026-10-22 (D89). An empty winter week is therefore an error here, not a
quiet week.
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
from ..times import to_text
from .client import AvcanError, Fetch, decode_json
from .forecasts import to_utc_z

SOURCE_ID = "avcan_min"
METHOD_VERSION = "min-ingest-v2"
LIST_URL = "https://api.avalanche.ca/min/submissions"
PUBLIC_URL = "https://avalanche.ca/mountain-information-network/submissions/{id}"
DEFAULT_RAW_DIR = Path("data/raw/min")
MAX_WINDOW_DAYS = 31
QUIET_DAYS = 6  # a winter window longer than this always holds reports somewhere in Canada
WINTER_MONTHS = (12, 1, 2, 3)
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


def _observed(item: dict, published: str | None) -> str:
    """When the person was out. Schema 1 gives a time. Schema 3 gives only the day: noon in Alberta
    (19:00 UTC) stands for it, or the time of posting if that came first."""
    if item.get("datetime"):
        return to_utc_z(item["datetime"])
    if not isinstance(item.get("date"), str):
        raise ValueError("no observation time or day")
    noon = f"{date.fromisoformat(item['date'][:10]).isoformat()}T19:00:00Z"
    return min(noon, published) if published and published[:10] == noon[:10] else noon


def trip_fields(item: dict) -> dict[str, Any]:
    """Schema 3 tick boxes that say something about wind: instability signs, and the aspects of wind slab avalanches."""
    out: dict[str, Any] = {}
    if item.get("instability"):
        out["trip.instability"] = item["instability"]
    slabs = [a for a in item.get("avalanches") or [] if a.get("problem") == "windSlab"]
    if slabs:
        out["trip.windSlabAspects"] = sorted({x for a in slabs for x in a.get("aspect") or []}) or ["aspect not given"]
    return out


def parse_submission(item: dict, region_id: str) -> Submission:
    """The fields we store from one report (no free text, no photo links). Reads data schemas 1 and 3."""
    sid = item.get("submissionID")
    loc = item.get("location") or {}
    if not sid or loc.get("latitude") is None or loc.get("longitude") is None:
        raise ValueError(f"submission without id or location: {str(item)[:120]}")
    published = to_utc_z(item["submissionDatetime"]) if item.get("submissionDatetime") else None
    observations = item.get("observations") or {}
    if observations:
        obs_types = sorted(observations)
    else:
        obs_types = ["avalanche", "trip_report"] if item.get("avalanches") else ["trip_report"]
    return Submission(
        submission_id=sid,
        observed_utc=_observed(item, published),
        published_utc=published,
        lat=float(loc["latitude"]),
        lon=float(loc["longitude"]),
        region_id=region_id,
        title=(item.get("title") or "").strip()[:120],
        url=PUBLIC_URL.format(id=sid),
        author=item.get("username"),
        obs_types=obs_types,
        wind={**wind_fields(observations), **trip_fields(item)},
        image_count=int(item.get("imageCount") or 0),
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
    unchanged: int = 0
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _get(fetch: Fetch, url: str, raw_path: Path, report: Report) -> Any:
    body = fetch(url)
    report.requests += 1
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    raw_path.write_bytes(body)
    return decode_json(body, url, raw_path)


def list_window(fetch: Fetch, start: date, end: date, raw_dir: Path, stamp: str, report: Report) -> list[dict]:
    """Every submission in one window, complete with its fields. The endpoint does not page."""
    url = f"{LIST_URL}?fromdate={start.isoformat()}&todate={end.isoformat()}"
    data = _get(fetch, url, raw_dir / f"list_{start.isoformat()}_{end.isoformat()}_{stamp}.json", report)
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise AvcanError(f"{url}: expected a list of reports under 'items'; the API may have changed")
    if not items and (end - start).days >= QUIET_DAYS and any(m in WINTER_MONTHS for m in (start.month, end.month)):
        report.errors.append(f"no report anywhere in {start}..{end}, in winter: the API may have moved")
    return items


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

    A report is written when it is new or its author edited it since (or always,
    with ``refresh``), so a rerun adds no rows. Writes one ``source_runs`` row
    unless ``log_run`` is False.
    """
    report = report if report is not None else Report()
    if not log_run:
        return _collect(conn, fetch, since, until, raw_dir, now, refresh, report)
    with logged_run(conn, SOURCE_ID, f"avcan min {since.isoformat()}..{until.isoformat()}") as run:
        _collect(conn, fetch, since, until, raw_dir, now, refresh, run.track(report))
    return report


@dataclass(frozen=True)
class RawReport:
    """One report inside our regions, exactly as the API gave it, and where its raw copy belongs."""

    submission: Submission
    path: Path
    body: bytes

    def is_unchanged(self) -> bool:
        return self.path.exists() and self.path.read_bytes() == self.body


def read_item(item: dict, boxes: dict[str, Box], raw_dir: Path) -> RawReport | None:
    """One report from the list, or None when it has no place or lies outside our regions."""
    loc = item.get("location") or {}
    if loc.get("latitude") is None or loc.get("longitude") is None:
        return None
    region_id = region_for(float(loc["latitude"]), float(loc["longitude"]), boxes)
    if region_id is None:
        return None
    sub = parse_submission(item, region_id)
    body = json.dumps(item, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return RawReport(sub, raw_dir / f"submission_{sub.submission_id}.json", body)


def _collect(conn: sqlite3.Connection, fetch: Fetch, since: date, until: date, raw_dir: Path, now: datetime | None,
             refresh: bool, report: Report) -> Report:
    now = now or datetime.now(UTC)
    stamp = now.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    fetched = to_text(now)
    boxes = region_boxes(conn)
    if not boxes:
        report.notes.append("no routes or summit grids loaded: nothing to match reports to (run mountain routes load)")
        return report
    stored = {r[0] for r in conn.execute("SELECT submission_id FROM min_submissions")}
    for start, end in date_windows(since, until):
        report.windows += 1
        changed: list[RawReport] = []
        for item in list_window(fetch, start, end, raw_dir, stamp, report):
            report.seen += 1
            try:
                raw = read_item(item, boxes, raw_dir)
            except (ValueError, TypeError, AttributeError) as exc:  # one odd report never loses the window
                sid = item.get("submissionID") if isinstance(item, dict) else None
                report.errors.append(f"report {sid or 'without id'} not read: {exc}")
                continue
            if raw is None:
                continue
            report.kept += 1
            if raw.submission.submission_id in stored and not refresh and raw.is_unchanged():
                report.unchanged += 1
                continue
            changed.append(raw)
        report.rows_written += store_submissions(conn, [(r.submission, str(r.path)) for r in changed], fetched)
        # The raw copy decides whether a report counts as unchanged next time, so it is written only
        # once the database has the report. A crash in between means one more upsert, not a lost edit.
        for r in changed:
            r.path.write_bytes(r.body)
        stored |= {r.submission.submission_id for r in changed}
    return report
