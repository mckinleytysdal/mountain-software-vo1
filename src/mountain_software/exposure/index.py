"""Module 4: relative exposure to potential wind loading.

Two methods are compared:

* B0, the baseline: a slope counts as "leeward" when it faces away from the
  wind, within a fixed angle. It ignores terrain shape, wind strength and snow.
* M1, the terrain index: for every hour, how much snow the wind could move
  (wind above a threshold, with fresh snow available), times how sheltered
  or exposed the point is from that hour's wind direction (Sx from the DEM).
  Sheltered hours add "loading", exposed hours add "scour".

The output is a RELATIVE index: points are ranked against the other points
of the same route and window, 0 = least exposure to potential loading, 1 =
most. It is not a hazard rating and says nothing about whether a slope will
avalanche.

Analogy: B0 asks "is this slope on the back side of the wind?". M1 asks
"how much snow was blowing around, and does this spot sit in a pocket where
blowing snow would drop, or on a bump where it gets stripped?".

How to read it: ``weather.py`` picks the hours that count, ``methods.py`` holds the formulas, and this
module runs them for a route or a summit grid and stores the result.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta

from ..times import as_utc, from_text, to_text

# The other modules reach the whole scoring through this one (``from ..exposure import index as ex``).
from .methods import (
    B0_VERSION,
    M1_VERSION,
    ExposureParams,
    PointResult,
    b0_leeward,
    relative_rank,
    score_point,
    snow_supply,
    sx_for_direction,
    transport_potential,
)
from .weather import (
    HourlyWeather,
    best_available_weather,
    blend_for_height,
    blend_weight,
    equal_hours,
    has_wind,
)

__all__ = [
    "B0_VERSION", "M1_VERSION", "STALE_HOURS", "ExposureParams", "HourlyWeather", "PointResult", "RouteExposure",
    "b0_leeward", "best_available_weather", "blend_for_height", "blend_weight", "default_as_of", "equal_hours",
    "has_wind", "peak_exposure", "relative_rank", "route_exposure", "score_all", "score_point", "snow_supply",
    "store_exposure", "sx_for_direction", "transport_potential",
]

log = logging.getLogger(__name__)


@dataclass
class RouteExposure:
    """One run: every point of one target scored over one window, with where its weather came from."""

    route_id: str
    as_of: datetime
    window_start: datetime
    window_end: datetime
    points: list[PointResult]
    newest_issue_time: datetime | None
    stitched_fraction: float
    params: ExposureParams
    # "route" (route_id is a route, PointResult.seq a route point) or "peak" (route_id is a peak's
    # summit grid, PointResult.seq a peak point id). Ranks are always within one target and window.
    kind: str = "route"

    @property
    def data_age_hours(self) -> float | None:
        if self.newest_issue_time is None:
            return None
        return (self.as_of - self.newest_issue_time).total_seconds() / 3600


def route_exposure(
    conn: sqlite3.Connection,
    route_id: str,
    as_of: datetime,
    params: ExposureParams | None = None,
    allow_stitched: bool = True,
) -> RouteExposure:
    """Score every route point for the ``window_hours`` ending at ``as_of``."""
    p = params or ExposureParams()
    dem = conn.execute("SELECT MAX(dem_id) FROM terrain_features WHERE route_id = ?", (route_id,)).fetchone()[0]
    pts = conn.execute(
        """SELECT tf.seq, tf.aspect_true_deg, rpc.cell_id, tf.dem_elev_m, wc.model_elev_m FROM terrain_features tf
           JOIN route_point_cells rpc ON rpc.route_id = tf.route_id AND rpc.seq = tf.seq AND rpc.model = ?
           JOIN weather_cells wc ON wc.cell_id = rpc.cell_id
           WHERE tf.route_id = ? AND tf.dem_id = ? ORDER BY tf.seq""",
        (p.model, route_id, dem),
    ).fetchall()
    if not pts:
        raise ValueError(f"route {route_id} needs route points with terrain features and weather cells")
    sx_rows = conn.execute(
        "SELECT seq, wind_from_true_deg, sx_deg FROM route_point_sx WHERE route_id = ? AND dmax_m = ? AND dem_id = ?",
        (route_id, p.sx_dmax_m, dem),
    ).fetchall()
    return _score(route_id, "route", conn, pts, sx_rows, as_of, p, allow_stitched)


def peak_exposure(
    conn: sqlite3.Connection,
    peak_id: str,
    as_of: datetime,
    params: ExposureParams | None = None,
    allow_stitched: bool = True,
) -> RouteExposure:
    """Score every summit-grid point of a peak, exactly as :func:`route_exposure` scores route points (P5-04)."""
    p = params or ExposureParams()
    dem = conn.execute("SELECT MAX(dem_id) FROM peak_terrain_features WHERE peak_id = ?", (peak_id,)).fetchone()[0]
    pts = conn.execute(
        """SELECT tf.point_id, tf.aspect_true_deg, ppc.cell_id, tf.dem_elev_m, wc.model_elev_m FROM peak_terrain_features tf
           JOIN peak_point_cells ppc ON ppc.peak_id = tf.peak_id AND ppc.point_id = tf.point_id AND ppc.model = ?
           JOIN weather_cells wc ON wc.cell_id = ppc.cell_id
           WHERE tf.peak_id = ? AND tf.dem_id = ? ORDER BY tf.point_id""",
        (p.model, peak_id, dem),
    ).fetchall()
    if not pts:
        raise ValueError(f"peak {peak_id} needs summit-grid points with terrain features and weather cells")
    sx_rows = conn.execute(
        "SELECT point_id, wind_from_true_deg, sx_deg FROM peak_point_sx WHERE peak_id = ? AND dmax_m = ? AND dem_id = ?",
        (peak_id, p.sx_dmax_m, dem),
    ).fetchall()
    return _score(peak_id, "peak", conn, pts, sx_rows, as_of, p, allow_stitched)


def _score(target_id: str, kind: str, conn: sqlite3.Connection, pts: list, sx_rows: list, as_of: datetime, p: ExposureParams,
           allow_stitched: bool) -> RouteExposure:
    """The steps both kinds of target share: weather per cell, equal hours, wind per point, then the score."""
    as_of = as_utc(as_of)
    start = as_of - timedelta(hours=p.window_hours)
    history_start = start - timedelta(hours=p.fresh_snow_hours)  # so the first scored hour knows its fresh snow
    sx: dict[int, dict[float, float]] = {}
    for seq, wind_from, value in sx_rows:
        sx.setdefault(seq, {})[wind_from] = value

    z_cells = {cell_id: z_cell for _, _, cell_id, _, z_cell in pts}
    stored = {c: best_available_weather(conn, c, history_start, as_of, as_of, allow_stitched, p.publication_lag_hours,
                                        p.wind_level) for c in z_cells}
    weather = equal_hours(stored, z_cells, start, p.wind_level)
    results = []
    for seq, aspect, cell_id, z_point, z_cell in pts:
        window = [w for w in weather[cell_id] if w.valid_time > start]
        history = [w for w in weather[cell_id] if w.valid_time <= start]
        if p.wind_level == "blend":
            window = blend_for_height(window, z_point, z_cell)
        r = score_point(window, aspect, sx.get(seq, {}), p, history)
        r.seq = seq
        results.append(r)

    # Provenance is about what was read, so it is counted before equal_hours blanks anything.
    read = [w for hours in stored.values() for w in hours if w.valid_time > start]
    stitched = sum(w.product == "historical_stitched" for w in read)
    return RouteExposure(
        route_id=target_id,
        as_of=as_of,
        window_start=start,
        window_end=as_of,
        points=results,
        newest_issue_time=max((w.issue_time for w in read if w.issue_time), default=None),
        stitched_fraction=stitched / len(read) if read else 1.0,
        params=p,
        kind=kind,
    )


def store_exposure(conn: sqlite3.Connection, ex: RouteExposure) -> int:
    """Write B0 and M1 rows to ``exposure_scores`` (routes) or ``peak_exposure_scores`` (summit grids),
    replacing the same run. Returns the number of rows."""
    table, key, point = ("exposure_scores", "route_id", "seq") if ex.kind == "route" else (
        "peak_exposure_scores", "peak_id", "point_id")
    as_of, start, end = to_text(ex.as_of), to_text(ex.window_start), to_text(ex.window_end)
    created = to_text(datetime.now(UTC))
    inputs = json.dumps(
        {
            "params": asdict(ex.params),
            "newest_issue_time_utc": to_text(ex.newest_issue_time) if ex.newest_issue_time else None,
            "stitched_fraction": ex.stitched_fraction,
        },
        sort_keys=True,
    )

    def row(r: PointResult, method: str, version: str, raw: float | None, rank: float | None, detail: dict) -> tuple:
        return (ex.route_id, r.seq, method, version, as_of, start, end, ex.data_age_hours, inputs, raw, rank,
                json.dumps(detail, sort_keys=True), created)

    m1_ranks = relative_rank([r.m1_net for r in ex.points])
    b0_ranks = relative_rank([r.b0_leeward_fraction for r in ex.points])
    rows = []
    for r, m1_rank, b0_rank in zip(ex.points, m1_ranks, b0_ranks, strict=True):
        rows.append(row(r, "B0", B0_VERSION, r.b0_leeward_fraction, b0_rank, {"hours_used": r.hours_used}))
        rows.append(row(r, "M1", M1_VERSION, r.m1_net, m1_rank, {
            "loading": r.m1_loading, "scour": r.m1_scour, "hours_used": r.hours_used, "hours_stitched": r.hours_stitched}))
    with conn:
        conn.execute(f"DELETE FROM {table} WHERE {key} = ? AND as_of_utc = ?", (ex.route_id, as_of))
        conn.executemany(
            f"""INSERT INTO {table} ({key}, {point}, method, method_version, as_of_utc, window_start_utc,
                window_end_utc, data_age_hours, inputs_json, raw_score, relative_index, detail_json, created_at_utc)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", rows)
    return len(rows)


# --- score everything for one time (P5-04) -----------------------------------------------------

STALE_HOURS = 36.0


def default_as_of(conn: sqlite3.Connection, now: datetime | None = None, stale_hours: float = STALE_HOURS) -> tuple[datetime, str]:
    """The time a fresh look should use: now (to the hour) when a model run was issued in the last
    ``stale_hours``; otherwise the newest hour the stored weather reaches, with the reason."""
    now = as_utc(now or datetime.now(UTC)).replace(minute=0, second=0, microsecond=0)

    def newest(sql: str) -> datetime | None:
        text = conn.execute(sql, (to_text(now),)).fetchone()[0]
        return from_text(text) if text else None

    issued = newest(
        "SELECT MAX(issue_time_utc) FROM forecast_snapshots WHERE product = 'single_run' AND issue_time_utc <= ?")
    if issued and (now - issued).total_seconds() / 3600 <= stale_hours:
        return now, f"now: the newest model run was issued {issued:%Y-%m-%d %H:%M} UTC"
    valid = newest("SELECT MAX(valid_time_utc) FROM forecast_snapshots WHERE valid_time_utc <= ?")
    if valid is None:
        return now, "now: no weather is stored yet"
    return valid, f"{valid:%Y-%m-%d %H:%M} UTC, the newest hour with stored weather (no model run in the last {stale_hours:.0f} h)"


def score_all(conn: sqlite3.Connection, as_of: datetime, params: ExposureParams | None = None) -> list[dict]:
    """Score and store every route and every summit grid for the window ending at ``as_of``.

    One failure is recorded and the rest go on. Returns one dict per target.
    """
    targets = [("route", r[0]) for r in conn.execute(
        "SELECT DISTINCT route_id FROM terrain_features ORDER BY route_id")]
    targets += [("peak", r[0]) for r in conn.execute(
        "SELECT DISTINCT peak_id FROM peak_terrain_features ORDER BY peak_id")]
    out = []
    for kind, target in targets:
        try:
            fn = route_exposure if kind == "route" else peak_exposure
            res = fn(conn, target, as_of, params)
            n = store_exposure(conn, res)
            ranked = sum(v is not None for v in relative_rank([p.m1_net for p in res.points]))
            out.append({"kind": kind, "id": target, "rows": n, "points": len(res.points), "m1_ranked": ranked,
                        "data_age_hours": res.data_age_hours, "error": None})
        except Exception as exc:  # noqa: BLE001 - one odd target never stops the others
            log.warning("%s %s not scored: %s: %s", kind, target, type(exc).__name__, exc)
            out.append({"kind": kind, "id": target, "rows": 0, "points": 0, "m1_ranked": 0,
                        "data_age_hours": None,
                        "error": str(exc) if isinstance(exc, ValueError) else f"{type(exc).__name__}: {exc}"})
    return out
