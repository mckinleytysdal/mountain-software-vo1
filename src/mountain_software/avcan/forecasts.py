"""Official Avalanche Canada forecasts: parse, store, and fetch the whole set.

We keep only what lets the app point to the forecast: which area, when it was
issued, until when it is valid, its title and its link. The forecast text and
danger ratings stay in the raw file (git-ignored): Avalanche Canada's terms
do not allow republishing them without written permission, and our output is
shown beside the official forecast, never merged into it.

Issue time and valid time are separate UTC fields, the same rule as weather.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..health.sources import logged_run
from ..times import to_text
from . import areas as ar
from .client import AREAS_URL, DEFAULT_RAW_DIR, METADATA_URL, PRODUCTS_URL, Fetch, fetch_and_save

SOURCE_ID = "avcan_forecasts"
METHOD_VERSION = "avcan-forecast-link-v1"


@dataclass(frozen=True)
class Forecast:
    product_id: str
    area_id: str
    date_issued_utc: str
    valid_until_utc: str
    timezone: str | None
    title: str
    url: str
    owner: str | None


def to_utc_z(text: str) -> str:
    """'2026-12-17T22:30:00.000Z' or '...+00:00' -> '2026-12-17T22:30:00Z'. A time without a zone is an error."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"missing timestamp: {text!r}")
    dt = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    return to_text(dt)


def parse_product(p: dict[str, Any]) -> Forecast | None:
    """The link and times of one forecast product; None for another type of product."""
    if p.get("type") != "avalancheforecast":
        return None
    report = p.get("report") or {}
    area_id = (p.get("area") or {}).get("id")
    if not area_id or not p.get("id") or not p.get("url"):
        raise ValueError(f"product without id, area or url: {str(p)[:120]}")
    issued, valid = to_utc_z(report.get("dateIssued")), to_utc_z(report.get("validUntil"))
    if valid <= issued:
        raise ValueError(f"product {p['id']}: validUntil {valid} is not after dateIssued {issued}")
    return Forecast(
        product_id=p["id"], area_id=area_id, date_issued_utc=issued, valid_until_utc=valid,
        timezone=report.get("timezone"), title=report.get("title") or "", url=p["url"],
        owner=(p.get("owner") or {}).get("display"),
    )


def parse_products(products: list[dict[str, Any]], errors: list[str] | None = None) -> list[Forecast]:
    """One :class:`Forecast` per avalanche forecast product. Other product types are skipped.

    With an ``errors`` list, a product we cannot read is described there and the others are kept.
    Without one, it raises.
    """
    if not isinstance(products, list):
        raise ValueError("products response is not a list")
    out = []
    for p in products:
        try:
            forecast = parse_product(p)
        except (ValueError, TypeError, AttributeError) as exc:
            if errors is None:
                raise
            errors.append(f"forecast product not read: {exc}")
            continue
        if forecast is not None:
            out.append(forecast)
    return out


def store_forecasts(conn: sqlite3.Connection, forecasts: list[Forecast], raw_path: str, fetched_utc: str) -> int:
    """Upsert on (area_id, date_issued_utc): fetching the same forecast again adds no row."""
    with conn:
        conn.executemany(
            """INSERT INTO avcan_forecasts (area_id, date_issued_utc, valid_until_utc, product_id, timezone, title,
                   url, owner, raw_path, fetched_utc, method_version)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(area_id, date_issued_utc) DO UPDATE SET valid_until_utc = excluded.valid_until_utc,
                   product_id = excluded.product_id, timezone = excluded.timezone, title = excluded.title,
                   url = excluded.url, owner = excluded.owner, raw_path = excluded.raw_path,
                   fetched_utc = excluded.fetched_utc, method_version = excluded.method_version""",
            [(f.area_id, f.date_issued_utc, f.valid_until_utc, f.product_id, f.timezone, f.title, f.url, f.owner,
              raw_path, fetched_utc, METHOD_VERSION) for f in forecasts],
        )
    return len(forecasts)


@dataclass
class Report:
    """Collector-style report (see ``health.sources.RunLog.track``)."""

    rows_written: int = 0
    areas: int = 0
    forecasts: int = 0
    peaks: dict | None = None
    errors: list[str] | None = None
    notes: list[str] | None = None

    def __post_init__(self):
        self.peaks = self.peaks or {}
        self.errors = self.errors or []
        self.notes = self.notes or []


def collect(
    conn: sqlite3.Connection,
    fetch: Fetch,
    raw_dir: Path = DEFAULT_RAW_DIR,
    now: datetime | None = None,
    report: Report | None = None,
    log_run: bool = True,
) -> Report:
    """Fetch areas, metadata and products; store areas and forecasts; map peaks to areas.

    Writes one ``source_runs`` row unless ``log_run`` is False (``mountain daily`` logs it).
    """
    report = report if report is not None else Report()
    if not log_run:
        return _collect(conn, fetch, raw_dir, now, report)
    with logged_run(conn, SOURCE_ID, "avcan forecasts") as run:
        _collect(conn, fetch, raw_dir, now, run.track(report))
    return report


def _collect(conn: sqlite3.Connection, fetch: Fetch, raw_dir: Path, now: datetime | None, report: Report) -> Report:
    now = now or datetime.now(UTC)
    stamp = to_text(now)
    areas = fetch_and_save(fetch, AREAS_URL, "areas", raw_dir, now)
    meta = fetch_and_save(fetch, METADATA_URL, "metadata", raw_dir, now)
    products = fetch_and_save(fetch, PRODUCTS_URL, "products", raw_dir, now)
    report.areas = ar.store_areas(conn, areas.data, ar.area_titles(meta.data), str(areas.raw_path), stamp)
    report.forecasts = store_forecasts(conn, parse_products(products.data, report.errors), str(products.raw_path),
                                       stamp)
    report.rows_written += report.areas + report.forecasts
    report.peaks = ar.map_peaks(conn, stamp)
    outside = [p for p, a in report.peaks.items() if a is None]
    if outside:
        report.notes.append(f"peaks outside every forecast area: {', '.join(outside)}")
    return report


def current_for_peaks(conn: sqlite3.Connection, now_utc: str) -> list[dict]:
    """Per mapped peak: its area and the newest forecast issued by ``now_utc``, with its link."""
    return [
        dict(r) for r in conn.execute(
            """SELECT pfa.peak_id, a.area_id, COALESCE(a.title, f.title) AS area_title, f.date_issued_utc,
                      f.valid_until_utc, f.url, f.owner, (f.valid_until_utc > ?) AS still_valid
               FROM peak_forecast_areas pfa
               JOIN avcan_areas a ON a.area_id = pfa.area_id
               LEFT JOIN avcan_forecasts f ON f.forecast_id = (
                   SELECT forecast_id FROM avcan_forecasts x WHERE x.area_id = pfa.area_id AND x.date_issued_utc <= ?
                   ORDER BY x.date_issued_utc DESC LIMIT 1)
               ORDER BY pfa.peak_id""",
            (now_utc, now_utc),
        )
    ]
