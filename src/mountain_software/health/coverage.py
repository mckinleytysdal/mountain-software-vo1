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
    route_id: str | None  # None for a peak's summit grid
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
    flagged_rows: int = 0  # stored weather rows with a quality_flag, for this route's or grid's cells
    kind: str = "route"  # "route" or "summit_grid"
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


ROUTE_CELLS = "SELECT cell_id FROM route_point_cells WHERE route_id = ?"
PEAK_CELLS = "SELECT cell_id FROM peak_point_cells WHERE peak_id = ?"


def _newest_forecast(conn: sqlite3.Connection, cells_sql: str, owner: str, now_stamp: str) -> tuple[str | None, str | None]:
    """Newest single-run issue time and the newest valid hour of runs issued by ``now``.

    ``cells_sql`` selects the cells of one route or one summit grid. Runs
    issued after ``now`` are ignored, so a past ``now`` sees only what was
    published by then.
    """
    row = conn.execute(
        f"""SELECT MAX(f.issue_time_utc), MAX(f.valid_time_utc)
           FROM forecast_snapshots f
           WHERE f.product = 'single_run' AND f.issue_time_utc <= ?
             AND f.cell_id IN ({cells_sql})""",
        (now_stamp, owner),
    ).fetchone()
    return row[0], row[1]


def _flagged(conn: sqlite3.Connection, cells_sql: str, owner: str) -> int:
    return _count(
        conn,
        f"SELECT COUNT(*) FROM forecast_snapshots WHERE quality_flag IS NOT NULL AND cell_id IN ({cells_sql})",
        (owner,),
    )


def _flags(cells: int, terrain: int, issue: str | None, age: float | None) -> tuple[tuple[str, ...], tuple[str, ...]]:
    flags, notes = [], []
    if not cells:
        notes.append("no weather cells")
    if not terrain:
        notes.append("no terrain features")
    if notes:
        flags.append("missing")
    if issue is None:
        flags.append("stale")
        notes.append("no single-run forecast stored")
    elif age is not None and age > STALE_AFTER_HOURS:
        flags.append("stale")
        notes.append(f"newest run issued {age:.0f} h ago (limit {STALE_AFTER_HOURS:.0f} h)")
    return tuple(flags), tuple(notes)


def _age(now_utc: datetime, issue: str | None) -> float | None:
    return round((now_utc - _parse_utc(issue)).total_seconds() / 3600.0, 1) if issue else None


def _count(conn: sqlite3.Connection, sql: str, args: tuple) -> int:
    return int(conn.execute(sql, args).fetchone()[0] or 0)


def coverage(conn: sqlite3.Connection, now_utc: datetime) -> list[CoverageRow]:
    """One :class:`CoverageRow` per loaded route, then one per peak summit grid.

    Routes come first, ordered by region and route; summit grids follow,
    ordered by region and peak.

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
        issue, valid = _newest_forecast(conn, ROUTE_CELLS, route_id, now_stamp)
        age = _age(now_utc, issue)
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
        flags, notes = _flags(int(r["cells"]), terrain, issue, age)
        peak_id, peak_name = peaks.get(route_id, (None, None))
        out.append(
            CoverageRow(
                region_id=r["region_id"], peak_id=peak_id, peak_name=peak_name, route_id=route_id,
                route_name=r["name"], route_points=int(r["route_points"]), cells=int(r["cells"]),
                newest_valid_utc=valid, newest_issue_utc=issue, data_age_hours=age, terrain_rows=terrain,
                exposure_runs=runs, observations=n_obs, labelled_observations=n_lab,
                flagged_rows=_flagged(conn, ROUTE_CELLS, route_id), flags=flags, notes=notes,
            )
        )
    out.extend(_summit_grids(conn, now_utc, now_stamp, labelled, marks))
    return out


def _summit_grids(conn: sqlite3.Connection, now_utc: datetime, now_stamp: str, labelled: tuple, marks: str) -> list[CoverageRow]:
    """Coverage of each peak's summit grid (peaks with rows in ``peak_points``)."""
    peaks = conn.execute(
        """SELECT p.peak_id, p.name, p.region_id, COUNT(pp.point_id) AS n FROM peaks p
           JOIN peak_points pp ON pp.peak_id = p.peak_id
           GROUP BY p.peak_id ORDER BY p.region_id, p.peak_id"""
    ).fetchall()
    out = []
    for peak_id, name, region_id, n_points in peaks:
        cells = _count(conn, "SELECT COUNT(DISTINCT cell_id) FROM peak_point_cells WHERE peak_id = ?", (peak_id,))
        terrain = _count(conn, "SELECT COUNT(*) FROM peak_terrain_features WHERE peak_id = ?", (peak_id,))
        issue, valid = _newest_forecast(conn, PEAK_CELLS, peak_id, now_stamp)
        age = _age(now_utc, issue)
        runs = 0
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'peak_exposure_scores'").fetchone():
            runs = _count(
                conn,
                "SELECT COUNT(*) FROM (SELECT DISTINCT method, method_version, as_of_utc FROM peak_exposure_scores "
                "WHERE peak_id = ?)",
                (peak_id,),
            )
        # Observations tied to the peak but to no route belong to its summit grid.
        obs_where = "peak_id = ? AND route_id IS NULL AND nearest_route_id IS NULL"
        n_obs = _count(conn, f"SELECT COUNT(*) FROM observations WHERE {obs_where}", (peak_id,))
        n_lab = _count(
            conn, f"SELECT COUNT(*) FROM observations WHERE {obs_where} AND wind_effect IN ({marks})", (peak_id, *labelled)
        )
        flags, notes = _flags(cells, terrain, issue, age)
        out.append(
            CoverageRow(
                region_id=region_id, peak_id=peak_id, peak_name=name, route_id=None, route_name="summit grid",
                route_points=int(n_points), cells=cells, newest_valid_utc=valid, newest_issue_utc=issue,
                data_age_hours=age, terrain_rows=terrain, exposure_runs=runs, observations=n_obs,
                labelled_observations=n_lab, flagged_rows=_flagged(conn, PEAK_CELLS, peak_id), kind="summit_grid",
                flags=flags, notes=notes,
            )
        )
    return out


COLUMNS = (
    ("region", 18), ("peak", 18), ("route or grid", 30), ("pts", 5), ("cells", 5), ("newest issue (UTC)", 20),
    ("age h", 6), ("newest valid (UTC)", 20), ("terrain", 7), ("runs", 4), ("obs", 4), ("lab", 4), ("qflag", 5), ("flags", 14),
)


def render_sources(sources: list[dict]) -> str:
    """Last run per registered source (from ``health.sources.sources_summary``)."""
    lines = ["sources (last run)"]
    for s in sources:
        if s["last_run_utc"] is None:
            lines.append(f"  {s['source_id']:18s}  never run")
        else:
            lines.append(
                f"  {s['source_id']:18s}  {s['last_run_utc']}  {s['last_status']:7s}  rows {s['last_rows']:<7d}  runs {s['runs']}"
            )
    return "\n".join(lines)


def render_stations(stations: list[dict]) -> str:
    """Newest measurement per station (from ``validation.stations.freshness``)."""
    lines = ["stations (newest measurement)"]
    for s in stations:
        if s["newest_utc"] is None:
            lines.append(f"  {s['station_id']:>4d}  {s['name']:16s} {s['region_id']:12s} no measurements stored")
        else:
            stale = "  STALE" if s["age_hours"] > STALE_AFTER_HOURS else ""
            lines.append(
                f"  {s['station_id']:>4d}  {s['name']:16s} {s['region_id']:12s} {s['newest_utc']}  "
                f"age {s['age_hours']:.1f} h  rows last 7 days {s['rows_7d']}{stale}"
            )
    return "\n".join(lines)


def render_table(
    rows: list[CoverageRow], now_utc: datetime, sources: list[dict] | None = None, stations: list[dict] | None = None
) -> str:
    """Fixed-width text table for the terminal, then the sources and stations sections when given."""
    tail = f"\n\n{render_sources(sources)}" if sources else ""
    tail += f"\n\n{render_stations(stations)}" if stations else ""
    if not rows:
        return "no routes loaded" + tail

    def label(r: CoverageRow) -> str:
        return r.route_id if r.kind == "route" else f"{r.peak_id} (summit grid)"


    def cell(value, width: int) -> str:
        text = "-" if value is None or value == "" else str(value)
        return text[:width].ljust(width)

    lines = [f"data coverage as of {_fmt_utc(now_utc)} (stale after {STALE_AFTER_HOURS:.0f} h since issue)"]
    lines.append("  ".join(cell(name, w) for name, w in COLUMNS).rstrip())
    lines.append("  ".join("-" * w for _, w in COLUMNS))
    for r in rows:
        values = (
            r.region_id, r.peak_id, label(r), r.route_points, r.cells, r.newest_issue_utc,
            None if r.data_age_hours is None else f"{r.data_age_hours:.1f}", r.newest_valid_utc,
            r.terrain_rows, r.exposure_runs, r.observations, r.labelled_observations, r.flagged_rows,
            ",".join(r.flags) or "ok",
        )
        lines.append("  ".join(cell(v, w) for v, (_, w) in zip(values, COLUMNS)).rstrip())
    notes = [(label(r), n) for r in rows for n in r.notes]
    if notes:
        lines.append("")
        lines.extend(f"{route_id}: {note}" for route_id, note in notes)
    return "\n".join(lines) + tail
