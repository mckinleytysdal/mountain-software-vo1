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
"""

from __future__ import annotations

import json
import math
import sqlite3
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime, timedelta

import numpy as np

from ..geo import angular_difference_deg

B0_VERSION = "b0-aspect-v1"
# v6: lead-0 snowfall gap filled from the previous published run (D75). v7: 10 m wind when 700 hPa lies below
# the model ground, and every point of a target is scored over the same hours (D87).
M1_VERSION = "m1-sx-transport-v7"


@dataclass(frozen=True)
class ExposureParams:
    # B0: leeward if aspect is within this many degrees of the downwind direction.
    b0_half_window_deg: float = 45.0
    # M1: which model wind drives transport. "blend" (default) = 10 m and
    # 700 hPa wind mixed by each point's height between the model surface
    # and the 700 hPa height. "700hPa" = free-atmosphere wind
    # near ridge-top height (default); "10m" = wind 10 m above the smoothed
    # model surface, which in these valleys rarely exceeds 20 km/h; "hybrid"
    # = 700 hPa speed with 10 m direction.
    wind_level: str = "blend"
    # M1: hourly wind (km/h) below which no snow is assumed to move.
    # The threshold is applied to ridge-top (700 hPa) wind by default. The
    # Avalanche Canada classes below describe ridge-top wind, which is why
    # they fit; Li & Pomeroy is a 10 m surface value, given for comparison.
    # Avalanche Canada: light wind (1-25 km/h) moves little snow; moderate
    # (25-40 km/h) is most conducive to wind slabs. Li & Pomeroy (1997) give
    # 7.7 m/s (28 km/h) mean for dry snow at 10 m over flat ground.
    transport_threshold_kmh: float = 25.0
    # M1: total blowing-snow transport grows with about the 4th power of wind
    # speed (Pomeroy, Gray & Landine 1991, via Pomeroy & Brun 2001).
    transport_exponent: float = 4.0
    # M1: fresh snow (cm) over the previous 72 h that counts as "full supply";
    # older snow still supplies a little (``old_snow_supply``).
    fresh_snow_full_cm: float = 20.0
    fresh_snow_hours: int = 72
    old_snow_supply: float = 0.2
    # M1: Sx search distance (must exist in route_point_sx). Winstral et al.
    # (2002) found 100 m best on a fine DEM; on a 30 m DEM that is only 3
    # cells, so 300 m (the MeteoIO/CHM default) is used, 100 m as a check.
    sx_dmax_m: float = 300.0
    # Window: hours before the as-of time that are summed.
    window_hours: int = 72
    # A run is published 1-3 h after its nominal time (Open-Meteo docs for
    # regional models). A run only counts as known once this lag has passed.
    publication_lag_hours: float = 3.0
    model: str = "gem_hrdps_continental"


# ------------------------------------------------------------------ weather


@dataclass
class HourlyWeather:
    valid_time: datetime
    wind_speed_kmh: float | None
    wind_from_deg: float | None
    snowfall_cm: float | None
    product: str
    issue_time: datetime | None
    # Filled only for wind_level "blend": both levels, so each route point
    # can mix them by its own height (see blend_for_height).
    speed_10m: float | None = None
    from_10m: float | None = None
    speed_700: float | None = None
    from_700: float | None = None
    z_700_m: float | None = None
    # Temperatures at the model surface (2 m) and at 700 hPa, for summit-height estimates.
    temp_2m_c: float | None = None
    temp_700_c: float | None = None


def _uv(speed: float, wind_from: float) -> tuple[float, float]:
    """East and north components of a wind given as speed and FROM-direction."""
    r = math.radians(wind_from)
    return -speed * math.sin(r), -speed * math.cos(r)


def blend_weight(z_point: float | None, z_cell: float | None, z_700: float | None) -> float | None:
    """0 at the model surface, 1 at the 700 hPa height, linear in between.

    In low pressure the 700 hPa level can sink below the model ground of a high cell. No air is
    there, so only the 10 m wind counts (0). This makes no jump: once the level is within 50 m of
    the ground, the two model winds are practically equal (D87).
    """
    if z_point is None or z_cell is None or z_700 is None:
        return None
    if z_700 <= z_cell:
        return 0.0
    return min(1.0, max(0.0, (z_point - z_cell) / (z_700 - z_cell)))


def blend_for_height(weather: list[HourlyWeather], z_point: float | None, z_cell: float | None) -> list[HourlyWeather]:
    """Wind at a route point's height, mixed from 10 m and 700 hPa wind.

    Analogy: the model knows the wind at the valley-floor model surface and
    at about 3,000 m. A point part-way up gets a mix in proportion to its
    height between the two. The mix is done on the wind's east and north
    components (so 350° and 10° average to 0°, not 180°). On 90 days at the
    Bosworth Upper ridge-top station this cut the mean error from 8.2 to
    7.2 km/h compared with 700 hPa wind alone (docs/stations.md).
    """
    out = []
    for w in weather:
        k = blend_weight(z_point, z_cell, w.z_700_m)
        if k is None or None in (w.speed_10m, w.from_10m, w.speed_700, w.from_700):
            out.append(HourlyWeather(w.valid_time, None, None, w.snowfall_cm, w.product, w.issue_time))
            continue
        u1, v1 = _uv(w.speed_10m, w.from_10m)
        u7, v7 = _uv(w.speed_700, w.from_700)
        u, v = u1 + k * (u7 - u1), v1 + k * (v7 - v1)
        speed = math.hypot(u, v)
        wind_from = math.degrees(math.atan2(-u, -v)) % 360.0 if speed > 0 else None
        out.append(HourlyWeather(w.valid_time, speed, wind_from, w.snowfall_cm, w.product, w.issue_time))
    return out


def has_wind(w: HourlyWeather, z_cell: float | None, wind_level: str) -> bool:
    """Whether this hour has the wind values the chosen level needs."""
    if wind_level != "blend":
        return w.wind_speed_kmh is not None and w.wind_from_deg is not None
    return None not in (z_cell, w.z_700_m, w.speed_10m, w.from_10m, w.speed_700, w.from_700)


def equal_hours(weather: dict[int, list[HourlyWeather]], z_cells: dict[int, float | None], start: datetime,
                wind_level: str) -> dict[int, list[HourlyWeather]]:
    """The same weather with every value blanked that not all cells have (D87).

    M1 is a sum over hours, so a cell with more usable hours would outrank its neighbours for that
    alone. Wind is compared after ``start`` (the scored hours), snowfall over the whole list, which
    includes the fresh-snow history. A cell without any usable wind does not hold back the others:
    it ends up with no scored hour itself.
    """
    wind = {c: {w.valid_time for w in ws if w.valid_time > start and has_wind(w, z_cells[c], wind_level)}
            for c, ws in weather.items()}
    used = [c for c in weather if wind[c]]
    if not used:
        return {c: [] for c in weather}
    hours = set.intersection(*(wind[c] for c in used))
    snow = set.intersection(*({w.valid_time for w in weather[c] if w.snowfall_cm is not None} for c in used))
    out = {}
    for c, ws in weather.items():
        out[c] = [replace(w, snowfall_cm=w.snowfall_cm if w.valid_time in snow else None,
                          **({} if w.valid_time in hours & wind[c] else {"wind_speed_kmh": None, "speed_10m": None}))
                  for w in ws]
    return out


def _parse(t: str | None) -> datetime | None:
    return None if t is None else datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def best_available_weather(
    conn: sqlite3.Connection,
    cell_id: int,
    start: datetime,
    end: datetime,
    as_of: datetime,
    allow_stitched: bool = True,
    publication_lag_hours: float = 3.0,
    wind_level: str = "700hPa",
) -> list[HourlyWeather]:
    """Hourly weather for one cell, using only forecasts published by ``as_of``.

    For each hour pick the most recent model run that was already published
    at ``as_of`` (issue time + publication lag <= as_of), i.e. the shortest
    lead time available then. This is what someone could have known at
    ``as_of``: no look-ahead. If no such run covers an
    hour and ``allow_stitched`` is True, fall back to the stitched archive
    value, which is flagged because its issue time is unknown. A stitched
    hour comes from a run issued at or shortly before that hour, so it only
    counts once ``valid time + publication lag <= as_of``.

    Hours run from just after ``start`` up to ``end`` (start excluded), so a
    72 h window has 72 values.

    HRDPS runs carry no snowfall at lead 0 (accumulation starts at lead 1).
    When the newest run's snowfall for an hour is missing, the next-newest
    published run's value for that hour is used (D75): still known by
    ``as_of``, and it stops every run's first hour from counting as no snow.
    """
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    extra = (", wind_speed_10m_kmh, wind_direction_10m_deg, wind_speed_700hpa_kmh, wind_direction_700hpa_deg,"
             " geopotential_height_700hpa_m, temperature_2m_c, temperature_700hpa_c")
    if wind_level in ("700hPa", "blend"):
        spd, dirn = "wind_speed_700hpa_kmh", "wind_direction_700hpa_deg"
    elif wind_level == "hybrid":
        # Speed from 700 hPa (ridge-top strength), direction from 10 m (closer
        # to terrain-steered flow). See docs/stations.md.
        spd, dirn = "wind_speed_700hpa_kmh", "wind_direction_10m_deg"
    elif wind_level == "10m":
        spd, dirn = "wind_speed_10m_kmh", "wind_direction_10m_deg"
    else:
        raise ValueError(f"unknown wind_level {wind_level!r}")
    rows = conn.execute(
        f"""SELECT valid_time_utc, issue_time_utc, {spd}, {dirn}, snowfall_cm{extra}
           FROM forecast_snapshots
           WHERE cell_id = ? AND product = 'single_run' AND valid_time_utc > ? AND valid_time_utc <= ? AND issue_time_utc <= ?
           ORDER BY valid_time_utc, issue_time_utc DESC""",
        (cell_id, start.strftime(fmt), end.strftime(fmt), (as_of - timedelta(hours=publication_lag_hours)).strftime(fmt)),
    ).fetchall()
    best: dict[str, HourlyWeather] = {}
    for r in rows:
        if r[0] in best:
            # Already have a newer run for this hour; only borrow a snowfall value it lacks (lead 0).
            if best[r[0]].snowfall_cm is None and r[4] is not None:
                best[r[0]] = replace(best[r[0]], snowfall_cm=r[4])
            continue
        best[r[0]] = HourlyWeather(_parse(r[0]), r[2], r[3], r[4], "single_run", _parse(r[1]), *r[5:12])
    if allow_stitched:
        for r in conn.execute(
            f"""SELECT valid_time_utc, {spd}, {dirn}, snowfall_cm{extra} FROM forecast_snapshots
               WHERE cell_id = ? AND product = 'historical_stitched' AND valid_time_utc > ? AND valid_time_utc <= ?""",
            (cell_id, start.strftime(fmt), min(end, as_of - timedelta(hours=publication_lag_hours)).strftime(fmt)),
        ):
            best.setdefault(r[0], HourlyWeather(_parse(r[0]), r[1], r[2], r[3], "historical_stitched", None, *r[4:11]))
    return [best[k] for k in sorted(best)]


# ------------------------------------------------------------------ B0


def b0_leeward(aspect_deg: float | None, wind_from_deg: float | None, half_window_deg: float) -> bool | None:
    """True if the slope faces downwind (within ``half_window_deg``).

    Wind FROM 270 (west) blows TOWARDS 90 (east); an east-facing slope is
    leeward. Flat ground (no aspect) or calm (no direction) gives None.
    """
    if aspect_deg is None or wind_from_deg is None:
        return None
    downwind = (wind_from_deg + 180.0) % 360.0
    return angular_difference_deg(aspect_deg, downwind) <= half_window_deg


# ------------------------------------------------------------------ M1


def transport_potential(wind_kmh: float | None, threshold_kmh: float, exponent: float) -> float:
    """Relative amount of snow the wind could move in one hour (0 if calm).

    (U / Ut)^n - 1 above the threshold Ut: zero at the threshold, then
    growing with the n-th power of wind speed (n = 4 for total transport).
    """
    if wind_kmh is None or wind_kmh <= threshold_kmh:
        return 0.0
    return (wind_kmh / threshold_kmh) ** exponent - 1.0


def snow_supply(recent_snowfall_cm: float, full_cm: float, old_snow: float) -> float:
    """0..1: how much loose snow is available to blow around."""
    return old_snow + (1.0 - old_snow) * min(1.0, max(0.0, recent_snowfall_cm) / full_cm)


def sx_for_direction(sx_by_dir: dict[float, float], wind_from_deg: float) -> float | None:
    """Sx for any direction, interpolated between the stored 10° directions."""
    if not sx_by_dir:
        return None
    dirs = sorted(sx_by_dir)
    step = dirs[1] - dirs[0] if len(dirs) > 1 else 360.0
    lo = (math.floor(wind_from_deg / step) * step) % 360.0
    hi = (lo + step) % 360.0
    if lo not in sx_by_dir or hi not in sx_by_dir:
        nearest = min(dirs, key=lambda d: angular_difference_deg(d, wind_from_deg))
        return sx_by_dir[nearest]
    f = ((wind_from_deg - lo) % 360.0) / step
    a, b = sx_by_dir[lo], sx_by_dir[hi]
    if a is None or b is None:
        return a if b is None else b
    return a + (b - a) * f


@dataclass
class PointResult:
    seq: int
    b0_leeward_fraction: float | None
    m1_loading: float
    m1_scour: float
    m1_net: float | None  # None: no hour with usable wind, which is not the same as no transport
    hours_used: int
    hours_stitched: int


def score_point(
    weather: list[HourlyWeather],
    aspect_deg: float | None,
    sx_by_dir: dict[float, float],
    p: ExposureParams,
    snow_history: list[HourlyWeather] | None = None,
) -> PointResult:
    """B0 and M1 for one route point over one window of hourly weather.

    ``snow_history`` holds the hours before the window, so the fresh-snow
    memory is complete from the first scored hour.
    """
    loading = scour = 0.0
    lee_weight = total_weight = 0.0
    snowfall = [(w.valid_time, w.snowfall_cm or 0.0) for w in (snow_history or []) + weather]
    used = stitched = 0
    for w in weather:
        if w.wind_speed_kmh is None or w.wind_from_deg is None:
            continue
        used += 1
        stitched += w.product == "historical_stitched"
        recent = sum(s for t, s in snowfall if w.valid_time - timedelta(hours=p.fresh_snow_hours) < t <= w.valid_time)
        q = transport_potential(w.wind_speed_kmh, p.transport_threshold_kmh, p.transport_exponent)
        q *= snow_supply(recent, p.fresh_snow_full_cm, p.old_snow_supply)
        lee = b0_leeward(aspect_deg, w.wind_from_deg, p.b0_half_window_deg)
        if lee is not None:
            total_weight += 1.0
            lee_weight += 1.0 if lee else 0.0
        sxv = sx_for_direction(sx_by_dir, w.wind_from_deg)
        if sxv is None or q == 0.0:
            continue
        shelter = math.sin(math.radians(sxv))  # -1..1, 0 = level upwind
        if shelter > 0:
            loading += q * shelter
        else:
            scour += q * -shelter
    return PointResult(
        seq=-1,
        b0_leeward_fraction=(lee_weight / total_weight) if total_weight else None,
        m1_loading=loading,
        m1_scour=scour,
        m1_net=(loading - scour) if used else None,
        hours_used=used,
        hours_stitched=stitched,
    )


def relative_rank(values: list[float | None]) -> list[float | None]:
    """Turn raw scores into 0..1 ranks within the set (ties share a rank).

    If every value is the same there is nothing to rank, so all ranks are
    None ("not informative") rather than a misleading 0.5.
    """
    finite = [v for v in values if v is not None and math.isfinite(v)]
    if not finite or (len(finite) > 1 and max(finite) == min(finite)):
        return [None] * len(values)
    arr = np.array(finite)
    out = []
    for v in values:
        if v is None or not math.isfinite(v):
            out.append(None)
        elif len(arr) == 1:
            out.append(0.5)
        else:
            below = float(np.sum(arr < v))
            equal = float(np.sum(arr == v))
            out.append((below + (equal - 1) / 2) / (len(arr) - 1))
    return out


@dataclass
class RouteExposure:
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


def _score(target_id: str, kind: str, conn: sqlite3.Connection, pts, sx_rows, as_of: datetime, p: ExposureParams,
           allow_stitched: bool) -> RouteExposure:
    start = as_of - timedelta(hours=p.window_hours)
    sx: dict[int, dict[float, float]] = {}
    for seq, d, v in sx_rows:
        sx.setdefault(seq, {})[d] = v

    z_cells = {cell_id: z_cell for _, _, cell_id, _, z_cell in pts}
    history_start = start - timedelta(hours=p.fresh_snow_hours)
    stored = {c: best_available_weather(conn, c, history_start, as_of, as_of, allow_stitched, p.publication_lag_hours,
                                        p.wind_level) for c in z_cells}
    weather = equal_hours(stored, z_cells, start, p.wind_level)
    results = []
    newest: datetime | None = None
    n_hours = n_stitched = 0
    for seq, aspect, cell_id, z_point, z_cell in pts:
        wx = [w for w in weather[cell_id] if w.valid_time > start]
        history = [w for w in weather[cell_id] if w.valid_time <= start]
        if p.wind_level == "blend":
            wx = blend_for_height(wx, z_point, z_cell)
        r = score_point(wx, aspect, sx.get(seq, {}), p, history)
        r.seq = seq
        results.append(r)
    for wx in stored.values():
        for w in (w for w in wx if w.valid_time > start):
            n_hours += 1
            n_stitched += w.product == "historical_stitched"
            if w.issue_time and (newest is None or w.issue_time > newest):
                newest = w.issue_time
    return RouteExposure(
        route_id=target_id,
        as_of=as_of,
        window_start=start,
        window_end=as_of,
        points=results,
        newest_issue_time=newest,
        stitched_fraction=(n_stitched / n_hours) if n_hours else 1.0,
        params=p,
        kind=kind,
    )


def store_exposure(conn: sqlite3.Connection, ex: RouteExposure) -> int:
    """Write B0 and M1 rows to ``exposure_scores`` (routes) or ``peak_exposure_scores`` (summit grids),
    replacing the same run."""
    table, key, point = ("exposure_scores", "route_id", "seq") if ex.kind == "route" else (
        "peak_exposure_scores", "peak_id", "point_id")
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    m1_rel = relative_rank([r.m1_net for r in ex.points])
    b0_rel = relative_rank([r.b0_leeward_fraction for r in ex.points])
    inputs = json.dumps(
        {
            "params": asdict(ex.params),
            "newest_issue_time_utc": ex.newest_issue_time.strftime(fmt) if ex.newest_issue_time else None,
            "stitched_fraction": ex.stitched_fraction,
        },
        sort_keys=True,
    )
    rows = []
    for r, m1r, b0r in zip(ex.points, m1_rel, b0_rel):
        detail = {"loading": r.m1_loading, "scour": r.m1_scour, "hours_used": r.hours_used, "hours_stitched": r.hours_stitched}
        rows.append((ex.route_id, r.seq, "B0", B0_VERSION, r.b0_leeward_fraction, b0r, json.dumps({"hours_used": r.hours_used})))
        rows.append((ex.route_id, r.seq, "M1", M1_VERSION, r.m1_net, m1r, json.dumps(detail, sort_keys=True)))
    with conn:
        conn.execute(
            f"DELETE FROM {table} WHERE {key} = ? AND as_of_utc = ?", (ex.route_id, ex.as_of.strftime(fmt))
        )
        conn.executemany(
            f"""INSERT INTO {table} ({key}, {point}, method, method_version, as_of_utc, window_start_utc,
                window_end_utc, data_age_hours, inputs_json, raw_score, relative_index, detail_json, created_at_utc)
               VALUES (?, ?, ?, ?, '{ex.as_of.strftime(fmt)}', '{ex.window_start.strftime(fmt)}',
                '{ex.window_end.strftime(fmt)}', ?, ?, ?, ?, ?, ?)""",
            [
                (rid, seq, m, v, ex.data_age_hours, inputs, raw, rel, det, datetime.now(UTC).strftime(fmt))
                for (rid, seq, m, v, raw, rel, det) in rows
            ],
        )
    return len(rows)


# ------------------------------------------------------------------ P5-04: score everything for one time

STALE_HOURS = 36.0


def default_as_of(conn: sqlite3.Connection, now: datetime | None = None, stale_hours: float = STALE_HOURS) -> tuple[datetime, str]:
    """The time a fresh look should use: now (to the hour) when a model run was issued in the last
    ``stale_hours``; otherwise the newest hour the stored weather reaches, with the reason."""
    now = (now or datetime.now(UTC)).astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    issued = _parse(conn.execute(
        "SELECT MAX(issue_time_utc) FROM forecast_snapshots WHERE product = 'single_run' AND issue_time_utc <= ?",
        (now.strftime("%Y-%m-%dT%H:%M:%SZ"),)).fetchone()[0])
    if issued and (now - issued).total_seconds() / 3600 <= stale_hours:
        return now, f"now: the newest model run was issued {issued:%Y-%m-%d %H:%M} UTC"
    valid = _parse(conn.execute(
        "SELECT MAX(valid_time_utc) FROM forecast_snapshots WHERE valid_time_utc <= ?",
        (now.strftime("%Y-%m-%dT%H:%M:%SZ"),)).fetchone()[0])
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
        except (ValueError, sqlite3.Error) as exc:
            out.append({"kind": kind, "id": target, "rows": 0, "points": 0, "m1_ranked": 0,
                        "data_age_hours": None, "error": str(exc)})
    return out
