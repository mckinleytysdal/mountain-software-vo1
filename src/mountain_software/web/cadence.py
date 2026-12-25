"""How often to crawl the web sources: daily, and every 6 h when a storm is forecast (P6-01, D78).

"Storm" here is a plain trigger on our own newest HRDPS run, not a forecast of anything:
somewhere over the loaded peaks, the next 24 h hold at least ``STORM_SNOW_CM`` of snowfall in one
weather cell, or a 700 hPa wind of at least ``STORM_WIND_700_KMH``. Storms are when guides write
reports and wind moves snow, so that is when a fresher crawl is worth the requests.

A scheduler calls ``mountain web crawl --if-due`` every hour; the command crawls only when the
newest run of that source is older than the interval.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

METHOD_VERSION = "web-cadence-v1"
CALM_HOURS = 24
STORM_HOURS = 6
STORM_SNOW_CM = 10.0
STORM_WIND_700_KMH = 60.0
MODEL = "gem_hrdps_continental"


@dataclass(frozen=True)
class Cadence:
    interval_hours: int
    storm: bool
    reason: str


def _stamp(t: datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def storm_signal(conn: sqlite3.Connection, now: datetime) -> tuple[float | None, float | None]:
    """(largest 24 h snowfall in one cell, strongest 700 hPa wind) from each cell's newest run, not older than 3 days
    (a run looks 2 days ahead, so an older one says nothing about the next 24 h)."""
    row = conn.execute(
        """WITH latest AS (
               SELECT cell_id, MAX(issue_time_utc) AS issue FROM forecast_snapshots
               WHERE model = ? AND issue_time_utc >= ? GROUP BY cell_id)
           SELECT MAX(snow), MAX(wind) FROM (
               SELECT f.cell_id, SUM(COALESCE(f.snowfall_cm, 0)) AS snow, MAX(f.wind_speed_700hpa_kmh) AS wind
               FROM forecast_snapshots f JOIN latest l ON l.cell_id = f.cell_id AND l.issue = f.issue_time_utc
               WHERE f.model = ? AND f.valid_time_utc > ? AND f.valid_time_utc <= ?
               GROUP BY f.cell_id)""",
        (MODEL, _stamp(now - timedelta(days=3)), MODEL, _stamp(now), _stamp(now + timedelta(hours=24))),
    ).fetchone()
    return (row[0], row[1]) if row else (None, None)


def cadence(conn: sqlite3.Connection, now: datetime) -> Cadence:
    snow, wind = storm_signal(conn, now)
    if snow is None and wind is None:
        return Cadence(CALM_HOURS, False, "no forecast for the next 24 h stored; daily")
    parts = []
    if snow is not None and snow >= STORM_SNOW_CM:
        parts.append(f"{snow:.0f} cm snowfall in one cell")
    if wind is not None and wind >= STORM_WIND_700_KMH:
        parts.append(f"{wind:.0f} km/h 700 hPa wind")
    if parts:
        return Cadence(STORM_HOURS, True, "storm in the next 24 h (" + ", ".join(parts) + "); every 6 h")
    return Cadence(CALM_HOURS, False, f"calm next 24 h (max {snow or 0:.0f} cm, {wind or 0:.0f} km/h at 700 hPa); daily")


def last_run(conn: sqlite3.Connection, source_id: str) -> datetime | None:
    row = conn.execute("SELECT MAX(finished_utc) FROM source_runs WHERE source_id = ?", (source_id,)).fetchone()
    return _parse(row[0]) if row and row[0] else None


def due(conn: sqlite3.Connection, source_id: str, now: datetime) -> tuple[bool, str]:
    c = cadence(conn, now)
    last = last_run(conn, source_id)
    if last is None:
        return True, f"never crawled; {c.reason}"
    age_h = (now - last).total_seconds() / 3600
    if age_h >= c.interval_hours:
        return True, f"last crawl {age_h:.1f} h ago; {c.reason}"
    return False, f"last crawl {age_h:.1f} h ago; {c.reason}"
