"""B0 and M1 for every DEM cell around a peak (P6-08).

``index.py`` scores 49 summit-grid points. This module scores every 30 m cell
of the same DEM window with the same rules, so the result can be drawn on a
topographic map. The arithmetic is ``score_point`` written for whole grids;
a test checks that both give the same numbers.

A window may also lie AHEAD of the as-of time. Then it uses the hours that
model runs already published by the as-of time forecast, and the result is a
prediction from terrain and forecast wind, not something anyone observed.

Ranks are within this map and this window only, among the cells where the wind passed the
transport threshold at least once. Lower ground where it never did has nothing to rank: with
those cells left in, their shared zero would land in the middle of the scale. Scores are sums over
hours, so only hours that every weather cell on the map has are summed: otherwise the cell with
more stored hours would rank higher for that reason alone. Ranks say which cells are more or less
exposed to potential loading than the others here, not how much snow moved: read them together
with ``transport_hours``.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from scipy.stats import rankdata

from ..terrain import dem as demmod
from ..terrain import features as tf
from ..terrain.pipeline import TerrainParams, compute_grids
from ..terrain.surface import METHOD_VERSION as SX_VERSION
from ..terrain.surface import sx_grid
from . import index as ex

METHOD_VERSION = f"exposure-surface-v1+{ex.M1_VERSION}+{ex.B0_VERSION}+{SX_VERSION}"
ROOT = Path(__file__).resolve().parents[3]


@dataclass
class PeakTerrain:
    peak_id: str
    summit_lat: float
    summit_lon: float
    grid: demmod.DemGrid
    slope: np.ndarray
    aspect_true: np.ndarray  # degrees from true north, NaN where flat
    landform: np.ndarray
    directions: tuple[float, ...]  # wind FROM, true degrees, evenly spaced from 0
    sx: np.ndarray  # (direction, row, col), degrees
    cell: np.ndarray  # weather cell id per DEM cell

    @property
    def scored(self) -> np.ndarray:
        return np.isfinite(self.sx).all(axis=0)


@dataclass
class SurfaceWindow:
    start: datetime
    end: datetime
    as_of: datetime
    m1_net: np.ndarray
    moved: np.ndarray  # True where the wind passed the transport threshold in at least one hour
    m1_rank: np.ndarray  # among the ``moved`` cells
    b0: np.ndarray  # fraction of hours the cell was leeward
    hours: int  # hours in the window
    hours_used: int  # hours scored: every weather cell on the map has usable wind (0 if the summit's has none)
    transport_hours: int  # of those, wind above the threshold at summit height
    max_wind_kmh: float | None
    snowfall_cm: float | None
    newest_issue: datetime | None
    stitched_fraction: float  # of the hours read, fresh-snow history included; their run times are unknown

    @property
    def is_forecast(self) -> bool:
        return self.end > self.as_of

    @property
    def data_age_hours(self) -> float | None:
        return None if self.newest_issue is None else (self.as_of - self.newest_issue).total_seconds() / 3600


def _dem_path(stored: str) -> Path:
    p = Path(stored.replace("\\", "/"))
    return p if p.is_absolute() or p.exists() else ROOT / p


def peak_terrain_surface(conn: sqlite3.Connection, peak_id: str, params: ex.ExposureParams | None = None,
                         terrain: TerrainParams | None = None) -> PeakTerrain:
    """Terrain grids, Sx and weather cell for every DEM cell of a peak's stored DEM window."""
    p, t = params or ex.ExposureParams(), terrain or TerrainParams()
    row = conn.execute(
        """SELECT d.path, d.sha256, k.summit_lat, k.summit_lon FROM peak_terrain_features f
           JOIN dem_sources d ON d.dem_id = f.dem_id JOIN peaks k ON k.peak_id = f.peak_id
           WHERE f.peak_id = ? ORDER BY f.dem_id DESC LIMIT 1""", (peak_id,)).fetchone()
    if row is None:
        raise ValueError(f"peak {peak_id} has no terrain yet; run: mountain terrain compute")
    path = _dem_path(row[0])
    if not path.exists():
        raise ValueError(f"the DEM window for {peak_id} is missing ({path.name}); run: mountain terrain compute")
    grid = demmod.read_grid(path)
    if grid.meta["sha256"] != row[1]:
        raise ValueError(f"the DEM window for {peak_id} changed since its terrain was computed; run: mountain terrain compute")
    pts = conn.execute(
        """SELECT pp.lat, pp.lon, c.cell_id FROM peak_points pp
           JOIN peak_point_cells c ON c.peak_id = pp.peak_id AND c.point_id = pp.point_id AND c.model = ?
           WHERE pp.peak_id = ? ORDER BY pp.point_id""", (p.model, peak_id)).fetchall()
    if not pts:
        raise ValueError(f"peak {peak_id} has no weather cells yet; run: mountain weather cells")
    cv = demmod.convergence_deg([row[3]], [row[2]], grid.crs)[0]  # varies < 0.1 degrees over a window this small
    g = compute_grids(grid, t)
    dirs = t.wind_directions_deg
    sx = sx_grid(grid.z, grid.res_m, [(d + cv) % 360.0 for d in dirs], p.sx_dmax_m, t.sx_window_deg, t.sx_increment_deg)
    # Each DEM cell takes the weather cell of the nearest summit-grid point.
    xs, ys = demmod.project_points([q[1] for q in pts], [q[0] for q in pts], grid.crs)
    rc = [grid.rowcol(x, y) for x, y in zip(xs, ys)]
    rr, cc = np.mgrid[0 : grid.z.shape[0], 0 : grid.z.shape[1]]
    nearest = np.argmin(np.stack([(rr - r) ** 2 + (cc - c) ** 2 for r, c in rc]), axis=0)
    cell = np.array([q[2] for q in pts])[nearest]
    return PeakTerrain(peak_id, row[2], row[3], grid, g.slope, tf.grid_to_true_deg(g.aspect_grid, cv), g.landform, dirs, sx, cell)


def rank(values: np.ndarray) -> np.ndarray:
    """``index.relative_rank`` for a grid: 0..1, ties share a rank, all NaN when nothing differs."""
    out = np.full(values.shape, np.nan)
    ok = np.isfinite(values)
    v = values[ok]
    if v.size > 1 and v.max() > v.min():
        out[ok] = (rankdata(v, method="average") - 1) / (v.size - 1)
    return out


def _sx_at(t: PeakTerrain, wind_from: np.ndarray, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    n = len(t.directions)
    pos = (wind_from % 360.0) / (360.0 / n)
    lo = np.floor(pos).astype(int) % n
    f = pos - np.floor(pos)
    a, b = t.sx[lo, rows, cols], t.sx[(lo + 1) % n, rows, cols]
    return a + (b - a) * f


def _usable(w: ex.HourlyWeather, z_cell: float | None, wind_level: str) -> bool:
    """Whether this hour has the wind values the chosen level needs."""
    if wind_level != "blend":
        return w.wind_speed_kmh is not None and w.wind_from_deg is not None
    return (z_cell is not None and w.z_700_m is not None and w.z_700_m > z_cell
            and None not in (w.speed_10m, w.from_10m, w.speed_700, w.from_700))


def _shared(sets) -> set[datetime]:
    sets = list(sets)
    return set.intersection(*sets) if sets else set()


def score_window(conn: sqlite3.Connection, t: PeakTerrain, start: datetime, end: datetime, as_of: datetime,
                 params: ex.ExposureParams | None = None, allow_stitched: bool = True) -> SurfaceWindow:
    """B0 and M1 for the hours after ``start`` up to ``end``, using only runs published by ``as_of``."""
    p = params or ex.ExposureParams()
    net = np.full(t.grid.z.shape, np.nan)
    b0 = np.full(t.grid.z.shape, np.nan)
    moved = np.zeros(t.grid.z.shape, dtype=bool)
    newest: datetime | None = None
    used = transport = 0
    max_wind = snow_total = None
    summit = tuple(int(round(v)) for v in t.grid.rowcol(*(q[0] for q in demmod.project_points(
        [t.summit_lon], [t.summit_lat], t.grid.crs))))
    weather = {}
    for cell_id in np.unique(t.cell[t.scored]):
        z_cell = conn.execute("SELECT model_elev_m FROM weather_cells WHERE cell_id = ?", (int(cell_id),)).fetchone()[0]
        get = lambda a, b: ex.best_available_weather(conn, int(cell_id), a, b, as_of, allow_stitched,  # noqa: E731
                                                     p.publication_lag_hours, p.wind_level)
        wx = [w for w in get(start, end) if _usable(w, z_cell, p.wind_level)]
        if wx:  # a cell with no usable wind stays unscored and does not hold back the others
            weather[cell_id] = z_cell, wx, get(start - timedelta(hours=p.fresh_snow_hours), end)
    shared = _shared({w.valid_time for w in wx} for _, wx, _ in weather.values())
    shared_snow = _shared({w.valid_time for w in snow if w.snowfall_cm is not None} for _, _, snow in weather.values())
    read = [w for _, _, both in weather.values() for w in both]
    for cell_id, (z_cell, wx, both) in weather.items():
        rows, cols = np.nonzero((t.cell == cell_id) & t.scored)
        wx = [w for w in wx if w.valid_time in shared]
        snowfall = [(w.valid_time, w.snowfall_cm) for w in both if w.valid_time in shared_snow]
        z, aspect = t.grid.z[rows, cols], t.aspect_true[rows, cols]
        total, lee, counted = np.zeros(z.size), np.zeros(z.size), np.zeros(z.size)
        any_transport = np.zeros(z.size, dtype=bool)
        here = (rows == summit[0]) & (cols == summit[1])
        is_summit_cell = t.cell[summit] == cell_id
        if is_summit_cell and wx:
            snow = [s for at, s in snowfall if at > start]
            snow_total = sum(snow) if snow else None
        for w in wx:
            if w.issue_time and (newest is None or w.issue_time > newest):
                newest = w.issue_time
            if p.wind_level == "blend":
                k = np.clip((z - z_cell) / (w.z_700_m - z_cell), 0.0, 1.0)
                (u1, v1), (u7, v7) = ex._uv(w.speed_10m, w.from_10m), ex._uv(w.speed_700, w.from_700)
                u, v = u1 + k * (u7 - u1), v1 + k * (v7 - v1)
                speed, wind_from = np.hypot(u, v), np.degrees(np.arctan2(-u, -v)) % 360.0
            else:
                speed, wind_from = np.full(z.size, w.wind_speed_kmh), np.full(z.size, w.wind_from_deg)
            blowing = speed > 0  # no direction in a dead calm
            off = np.abs(aspect - (wind_from + 180.0) % 360.0)
            has = np.isfinite(aspect) & blowing
            counted += has
            lee += has & (np.minimum(off, 360.0 - off) <= p.b0_half_window_deg)
            recent = sum(s for at, s in snowfall if w.valid_time - timedelta(hours=p.fresh_snow_hours) < at <= w.valid_time)
            q = np.where(speed > p.transport_threshold_kmh, (speed / p.transport_threshold_kmh) ** p.transport_exponent - 1.0, 0.0)
            any_transport |= q > 0
            q *= ex.snow_supply(recent, p.fresh_snow_full_cm, p.old_snow_supply)
            total += q * np.sin(np.radians(_sx_at(t, wind_from, rows, cols)))
            if is_summit_cell and here.any():
                s = float(speed[here][0])
                used += 1
                transport += s > p.transport_threshold_kmh
                max_wind = s if max_wind is None else max(max_wind, s)
        if wx:
            net[rows, cols], moved[rows, cols] = total, any_transport
            with np.errstate(invalid="ignore", divide="ignore"):
                b0[rows, cols] = np.where(counted > 0, lee / counted, np.nan)
    return SurfaceWindow(start, end, as_of, net, moved, rank(np.where(moved, net, np.nan)), b0,
                         int((end - start).total_seconds() // 3600), used, transport,
                         max_wind, snow_total, newest,
                         sum(w.product == "historical_stitched" for w in read) / len(read) if read else 0.0)
