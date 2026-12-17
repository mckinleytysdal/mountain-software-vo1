"""Data coverage and freshness, one row per route.

Analogy: before a trip you check what you have in the pack (route, map,
forecast, notes) and how old each thing is. This module does the same for
the database: per route, what data exists, how old the newest forecast is,
and what is missing.

Freshness is decided by the newest *issue* time of a true single-run
forecast, not by its valid time. A run issued three days ago can still have
valid hours in the future, but it is three-day-old information. Stitched
archive values have no known issue time, so they never count as fresh.

``coverage`` only reads the database and takes ``now_utc`` as an argument,
so the same inputs always give the same answer (no hidden clock).
"""

from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime

from ..viewer.data import LABELLED_WIND_EFFECTS, routes_summary

STALE_AFTER_HOURS = 36.0


@dataclass(frozen=True)
class CoverageRow:
    region_id: str
    peak_id: str | None
    peak_name: str | None
    route_id: str
    route_name: str
    route_points: int
    cells: int
    newest_valid_utc: str | None
    newest_issue_utc: str | None
    data_age_hours: float | None
    terrain_rows: int
    exposure_runs: int
    observations: int
    labelled_observations: int
    flags: tuple[str, ...] = ()
    notes: tuple[str, ...] = field(default=())

    def as_dict(self) -> dict:
        d = asdict(self)
        d["flags"] = list(self.flags)
        d["notes"] = list(self.notes)
        return d


def _parse_utc(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def _fmt_utc(when: datetime) -> str:
    return when.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _newest_forecast(conn: sqlite3.Connection, route_id: str, now_stamp: str) -> tuple[str | None, str | None]:
    """Newest single-run issue time and the newest valid hour of runs issued by ``now``.

    Runs issued after ``now`` are ignored, so a past ``now`` sees only what
    was published by then.
    """
    row = conn.execute(
        """SELECT MAX(f.issue_time_utc), MAX(f.valid_time_utc)
           FROM forecast_snapshots f
           WHERE f.product = 'single_run' AND f.issue_time_utc <= ?
             AND f.cell_id IN (SELECT cell_id FROM route_point_cells WHERE route_id = ?)""",
        (now_stamp, route_id),
    ).fetchone()
    return row[0], row[1]


def _count(conn: sqlite3.Connection, sql: str, args: tuple) -> int:
    return int(conn.execute(sql, args).fetchone()[0] or 0)


def coverage(conn: sqlite3.Connection, now_utc: datetime) -> list[CoverageRow]:
    """One :class:`CoverageRow` per loaded route, ordered by region and route.

    Flags:
    - ``missing``: the route has no weather cells or no terrain features.
    - ``stale``: the newest single-run forecast was issued more than
      ``STALE_AFTER_HOURS`` before ``now_utc``, or no single run is stored.
    """
    if now_utc.tzinfo is None:
        raise ValueError("now_utc must be timezone-aware (UTC)")
    now_stamp = _fmt_utc(now_utc)
    peaks = {
        r[0]: (r[1], r[2])
        for r in conn.execute(
            "SELECT r.route_id, r.peak_id, p.name FROM routes r LEFT JOIN peaks p ON p.peak_id = r.peak_id"
        )
    }
    labelled = tuple(LABELLED_WIND_EFFECTS)
    marks = ",".join("?" * len(labelled))
    out = []
    for r in routes_summary(conn):
        route_id = r["route_id"]
        issue, valid = _newest_forecast(conn, route_id, now_stamp)
        age = round((now_utc - _parse_utc(issue)).total_seconds() / 3600.0, 1) if issue else None
        terrain = _count(conn, "SELECT COUNT(*) FROM terrain_features WHERE route_id = ?", (route_id,))
        runs = _count(
            conn,
            "SELECT COUNT(*) FROM (SELECT DISTINCT method, method_version, as_of_utc FROM exposure_scores WHERE route_id = ?)",
            (route_id,),
        )
        obs_where = "(route_id = ? OR (route_id IS NULL AND nearest_route_id = ?))"
        n_obs = _count(conn, f"SELECT COUNT(*) FROM observations WHERE {obs_where}", (route_id, route_id))
        n_lab = _count(
            conn,
            f"SELECT COUNT(*) FROM observations WHERE {obs_where} AND wind_effect IN ({marks})",
            (route_id, route_id, *labelled),
        )
        flags, notes = [], []
        if not r["cells"]:
            notes.append("no weather cells")
        if not terrain:
            notes.append("no terrain features")
        if notes:
            flags.append("missing")
        if issue is None:
            flags.append("stale")
            notes.append("no single-run forecast stored")
        elif age > STALE_AFTER_HOURS:
            flags.append("stale")
            notes.append(f"newest run issued {age:.0f} h ago (limit {STALE_AFTER_HOURS:.0f} h)")
        peak_id, peak_name = peaks.get(route_id, (None, None))
        out.append(
            CoverageRow(
                region_id=r["region_id"], peak_id=peak_id, peak_name=peak_name, route_id=route_id,
                route_name=r["name"], route_points=int(r["route_points"]), cells=int(r["cells"]),
                newest_valid_utc=valid, newest_issue_utc=issue, data_age_hours=age, terrain_rows=terrain,
                exposure_runs=runs, observations=n_obs, labelled_observations=n_lab,
                flags=tuple(flags), notes=tuple(notes),
            )
        )
    return out


COLUMNS = (
    ("region", 18), ("peak", 18), ("route", 26), ("pts", 5), ("cells", 5), ("newest issue (UTC)", 20),
    ("age h", 6), ("newest valid (UTC)", 20), ("terrain", 7), ("runs", 4), ("obs", 4), ("lab", 4), ("flags", 14),
)


def render_table(rows: list[CoverageRow], now_utc: datetime) -> str:
    """Fixed-width text table for the terminal."""
    if not rows:
        return "no routes loaded"

    def cell(value, width: int) -> str:
        text = "-" if value is None or value == "" else str(value)
        return text[:width].ljust(width)

    lines = [f"data coverage as of {_fmt_utc(now_utc)} (stale after {STALE_AFTER_HOURS:.0f} h since issue)"]
    lines.append("  ".join(cell(name, w) for name, w in COLUMNS).rstrip())
    lines.append("  ".join("-" * w for _, w in COLUMNS))
    for r in rows:
        values = (
            r.region_id, r.peak_id, r.route_id, r.route_points, r.cells, r.newest_issue_utc,
            None if r.data_age_hours is None else f"{r.data_age_hours:.1f}", r.newest_valid_utc,
            r.terrain_rows, r.exposure_runs, r.observations, r.labelled_observations, ",".join(r.flags) or "ok",
        )
        lines.append("  ".join(cell(v, w) for v, (_, w) in zip(values, COLUMNS)).rstrip())
    notes = [(r.route_id, n) for r in rows for n in r.notes]
    if notes:
        lines.append("")
        lines.extend(f"{route_id}: {note}" for route_id, note in notes)
    return "\n".join(lines)
