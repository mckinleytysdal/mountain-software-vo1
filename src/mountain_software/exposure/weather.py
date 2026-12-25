"""Which weather counts: the hours that were known at a moment, and the wind at a point's height.

This is the fetch side of the scoring. The rules here decide what enters it:

- No look-ahead: a model run counts only once it was published by the as-of time.
- Of the published runs, the newest one wins for each hour.
- Every cell of a target is compared over the same hours.

The scoring maths is in ``methods.py``; ``index.py`` puts the two together.
"""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from ..geo import wind_to_uv
from ..times import as_utc, from_text, to_text

# wind level -> the stored (speed, direction) columns that go into HourlyWeather's main wind.
WIND_COLUMNS = {
    "blend": ("wind_speed_700hpa_kmh", "wind_direction_700hpa_deg"),  # then mixed per point, see blend_for_height
    "700hPa": ("wind_speed_700hpa_kmh", "wind_direction_700hpa_deg"),
    # Speed from 700 hPa (ridge-top strength), direction from 10 m (closer to terrain-steered flow).
    # See docs/stations.md.
    "hybrid": ("wind_speed_700hpa_kmh", "wind_direction_10m_deg"),
    "10m": ("wind_speed_10m_kmh", "wind_direction_10m_deg"),
}


def _columns(wind_level: str) -> str:
    """The value columns of ``forecast_snapshots``, in the order HourlyWeather takes them."""
    speed, direction = WIND_COLUMNS[wind_level]
    return (f"{speed}, {direction}, snowfall_cm, wind_speed_10m_kmh, wind_direction_10m_deg, wind_speed_700hpa_kmh,"
            " wind_direction_700hpa_deg, geopotential_height_700hpa_m, temperature_2m_c, temperature_700hpa_c")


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
        u1, v1 = wind_to_uv(w.speed_10m, w.from_10m)
        u7, v7 = wind_to_uv(w.speed_700, w.from_700)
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
    if wind_level not in WIND_COLUMNS:
        raise ValueError(f"unknown wind_level {wind_level!r}")
    published_by = as_utc(as_of) - timedelta(hours=publication_lag_hours)
    best = _newest_runs(conn, cell_id, start, end, published_by, wind_level)
    if allow_stitched:
        for w in _stitched(conn, cell_id, start, min(as_utc(end), published_by), wind_level):
            best.setdefault(w.valid_time, w)
    return [best[t] for t in sorted(best)]


def _newest_runs(conn: sqlite3.Connection, cell_id: int, start: datetime, end: datetime, published_by: datetime,
                 wind_level: str) -> dict[datetime, HourlyWeather]:
    """Per hour, the value of the newest run issued at or before ``published_by``."""
    rows = conn.execute(
        f"""SELECT valid_time_utc, issue_time_utc, {_columns(wind_level)}
           FROM forecast_snapshots
           WHERE cell_id = ? AND product = 'single_run' AND valid_time_utc > ? AND valid_time_utc <= ? AND issue_time_utc <= ?
           ORDER BY valid_time_utc, issue_time_utc DESC""",
        (cell_id, to_text(start), to_text(end), to_text(published_by)),
    ).fetchall()
    best: dict[str, HourlyWeather] = {}  # by stored text: older runs are most rows, and parsing their times is slow
    for valid, issued, *values in rows:
        snowfall = values[2]
        if valid not in best:
            best[valid] = HourlyWeather(from_text(valid), *values[:3], "single_run", from_text(issued), *values[3:])
        elif best[valid].snowfall_cm is None and snowfall is not None:
            # A newer run covers this hour already; only borrow the snowfall it lacks at lead 0.
            best[valid] = replace(best[valid], snowfall_cm=snowfall)
    return {w.valid_time: w for w in best.values()}


def _stitched(conn: sqlite3.Connection, cell_id: int, start: datetime, end: datetime, wind_level: str) -> list[HourlyWeather]:
    """Archive values after ``start`` up to ``end``. Which run each came from is unknown."""
    rows = conn.execute(
        f"""SELECT valid_time_utc, {_columns(wind_level)} FROM forecast_snapshots
           WHERE cell_id = ? AND product = 'historical_stitched' AND valid_time_utc > ? AND valid_time_utc <= ?""",
        (cell_id, to_text(start), to_text(end)))
    return [HourlyWeather(from_text(valid), *values[:3], "historical_stitched", None, *values[3:]) for valid, *values in rows]
