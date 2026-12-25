"""Conditions summary for one peak at one moment, with no look-ahead (P4-01).

Analogy: the notes you would scribble before a trip, but only from what was
on the table at that moment: the forecasts already published, the stored
exposure run, the official bulletin issued by then. Tomorrow's model run is
not allowed in, even if it is in the database now. Every number says how old
it is, and gaps become caveats rather than errors.

Which weather: the model cell holding the summit point (summit-grid peaks),
or, for a peak with only a route, the cell of that route's highest point.
Ridge-top wind is the model's 700 hPa wind (about 3,000 m, D43): the summit
is above the 10 m wind's smoothed model surface. Summit temperature is read
off the straight line between the 2 m temperature at the model surface and
the 700 hPa temperature at its height, extended to the summit height.

This is a summary of model data and stored research output. It is not a
hazard rating, and the official Avalanche Canada forecast is the reference.
"""

from __future__ import annotations

import math
import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta

from ..exposure.index import ExposureParams, HourlyWeather, best_available_weather
from ..times import as_utc, from_text, to_text

METHOD_VERSION = "conditions-summary-v2"  # v2: summit temperature above 700 hPa (D74), summit-grid runs (D73)
FMT = "%Y-%m-%dT%H:%M:%SZ"
STALE_AFTER_HOURS = 36.0
WIND_WINDOW_HOURS = 72
SNOW_WINDOWS = {"24h": 24, "72h": 72, "7d": 168}
TOP_POINTS = 5


def circular_mean_deg(directions: list[float], weights: list[float] | None = None) -> tuple[float | None, float]:
    """Mean of compass directions (350 and 10 give 0, not 180), and how tightly they agree (0..1).

    Each direction becomes an arrow of length 1 (or its weight); the arrows are
    added, and the result's direction is the mean. The result's length divided
    by the total weight is 1 when all directions agree and near 0 when they
    are spread all round the compass.
    """
    if not directions:
        return None, 0.0
    w = weights or [1.0] * len(directions)
    x = sum(wi * math.sin(math.radians(d)) for d, wi in zip(directions, w))
    y = sum(wi * math.cos(math.radians(d)) for d, wi in zip(directions, w))
    total = sum(w)
    r = math.hypot(x, y) / total if total else 0.0
    if r < 1e-9:
        return None, 0.0
    return round(math.degrees(math.atan2(x, y)) % 360.0, 1) % 360.0, round(r, 3)


STANDARD_LAPSE_C_PER_M = 0.0065


def gap_note(name: str, known: list[datetime], as_of: datetime, hours: int, lag_h: float) -> str | None:
    """A caveat for missing hours in a window, or None. Hours missing only at the very end, within the
    publication lag, are archive hours not yet published at ``as_of``: said once, not counted as a gap."""
    anchor = as_of.replace(minute=0, second=0, microsecond=0)  # model hours are whole hours; as_of may not be
    expected = {anchor - timedelta(hours=h) for h in range(hours)}
    missing = sorted(expected - set(known))
    if not missing:
        return None
    if all(m > as_of - timedelta(hours=lag_h) for m in missing):
        return f"{name}: the last {len(missing)} h were not yet published at this time (archive values arrive with a lag)"
    return f"{name}: {hours - len(missing)} of {hours} hours known by this time"


def summit_temperature(w: HourlyWeather, z_cell: float | None, z_summit: float | None) -> float | None:
    """Temperature at summit height from the 2 m and 700 hPa values.

    Between the model ground and the 700 hPa height: straight line in height. Above the 700 hPa
    height: the 700 hPa value with the standard lapse rate (6.5 C per km). Extending the straight
    line above 700 hPa would turn a valley inversion into false summit warmth (D74).
    """
    if None in (w.temp_2m_c, w.temp_700_c, w.z_700_m, z_cell, z_summit) or w.z_700_m <= z_cell:
        return None
    if z_summit > w.z_700_m:
        return w.temp_700_c - STANDARD_LAPSE_C_PER_M * (z_summit - w.z_700_m)
    k = (z_summit - z_cell) / (w.z_700_m - z_cell)
    return w.temp_2m_c + k * (w.temp_700_c - w.temp_2m_c)


@dataclass
class ConditionsSummary:
    peak_id: str
    as_of_utc: str
    method_version: str = METHOD_VERSION
    cell_id: int | None = None
    cell_source: str | None = None  # 'summit point' or 'highest route point'
    summit_elev_m: float | None = None
    snowfall_cm: dict[str, float | None] = field(default_factory=dict)
    snowfall_hours: dict[str, int] = field(default_factory=dict)
    wind_hours: int = 0
    wind_max_kmh: float | None = None
    wind_mean_kmh: float | None = None
    wind_prevailing_from_deg: float | None = None
    wind_direction_agreement: float = 0.0
    hours_above_transport: int = 0
    transport_threshold_kmh: float = 25.0
    temp_min_c: float | None = None
    temp_max_c: float | None = None
    newest_run_utc: str | None = None
    data_age_hours: float | None = None
    stitched_hours: int = 0
    exposure_run: dict | None = None
    top_points: list[dict] = field(default_factory=list)
    # P5-04: the newest stored run of the peak's summit grid (ranked within the grid), and its top points.
    summit_run: dict | None = None
    summit_points: list[dict] = field(default_factory=list)
    official_forecast: dict | None = None
    caveats: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


def _peak_cell(conn: sqlite3.Connection, peak_id: str, model: str) -> tuple[int | None, float | None, float | None, str | None]:
    """(cell_id, cell model elevation, summit or point elevation, source)."""
    row = conn.execute(
        """SELECT c.cell_id, w.model_elev_m, p.published_elev_m FROM peak_point_cells c
           JOIN weather_cells w USING (cell_id) JOIN peaks p USING (peak_id)
           WHERE c.peak_id = ? AND c.point_id = 0 AND c.model = ?""",
        (peak_id, model),
    ).fetchone()
    if row:
        return row[0], row[1], row[2], "summit point"
    row = conn.execute(
        """SELECT c.cell_id, w.model_elev_m, COALESCE(tf.dem_elev_m, rp.ele_gpx_m) AS z
           FROM routes r JOIN route_points rp USING (route_id)
           JOIN route_point_cells c ON c.route_id = rp.route_id AND c.seq = rp.seq AND c.model = ?
           JOIN weather_cells w ON w.cell_id = c.cell_id
           LEFT JOIN terrain_features tf ON tf.route_id = rp.route_id AND tf.seq = rp.seq
           WHERE r.peak_id = ? ORDER BY z DESC LIMIT 1""",
        (model, peak_id),
    ).fetchone()
    if row:
        return row[0], row[1], row[2], "highest route point"
    return None, None, None, None


def _exposure(conn: sqlite3.Connection, peak_id: str, as_of: str) -> tuple[dict | None, list[dict]]:
    """Newest stored exposure run of the peak's routes whose window ended by ``as_of``; top points where B0 and M1 agree."""
    run = conn.execute(
        """SELECT e.route_id, e.as_of_utc, e.data_age_hours FROM exposure_scores e JOIN routes r USING (route_id)
           WHERE r.peak_id = ? AND e.window_end_utc <= ? GROUP BY e.route_id, e.as_of_utc
           HAVING COUNT(DISTINCT e.method) = 2 ORDER BY e.as_of_utc DESC, e.route_id LIMIT 1""",
        (peak_id, as_of),
    ).fetchone()
    if run is None:
        return None, []
    rows = conn.execute(
        """SELECT m.seq, m.relative_index AS m1, b.relative_index AS b0, p.lat, p.lon, p.distance_along_m
           FROM exposure_scores m
           JOIN exposure_scores b ON b.route_id = m.route_id AND b.seq = m.seq AND b.as_of_utc = m.as_of_utc AND b.method = 'B0'
           JOIN route_points p ON p.route_id = m.route_id AND p.seq = m.seq
           WHERE m.route_id = ? AND m.as_of_utc = ? AND m.method = 'M1'
             AND m.relative_index IS NOT NULL AND b.relative_index IS NOT NULL""",
        (run[0], run[1]),
    ).fetchall()
    ranked = sorted(rows, key=lambda r: (-min(r[1], r[2]), -r[1], r[0]))[:TOP_POINTS]
    top = [{"seq": r[0], "m1_relative": round(r[1], 3), "b0_relative": round(r[2], 3),
            "both_at_least": round(min(r[1], r[2]), 3), "lat": r[3], "lon": r[4],
            "km_along": round(r[5] / 1000, 2)} for r in ranked]
    return {"route_id": run[0], "as_of_utc": run[1], "data_age_hours": run[2]}, top


def _summit_exposure(conn: sqlite3.Connection, peak_id: str, as_of: str) -> tuple[dict | None, list[dict]]:
    """Newest stored summit-grid run of the peak ending by ``as_of``; top points where B0 and M1 agree."""
    run = conn.execute(
        """SELECT as_of_utc, data_age_hours FROM peak_exposure_scores WHERE peak_id = ? AND window_end_utc <= ?
           GROUP BY as_of_utc HAVING COUNT(DISTINCT method) = 2 ORDER BY as_of_utc DESC LIMIT 1""",
        (peak_id, as_of),
    ).fetchone()
    if run is None:
        return None, []
    rows = conn.execute(
        """SELECT m.point_id, m.relative_index, b.relative_index, pp.lat, pp.lon, t.dem_elev_m, t.aspect_true_deg,
                  t.landform_class
           FROM peak_exposure_scores m
           JOIN peak_exposure_scores b ON b.peak_id = m.peak_id AND b.point_id = m.point_id
                AND b.as_of_utc = m.as_of_utc AND b.method = 'B0'
           JOIN peak_points pp ON pp.peak_id = m.peak_id AND pp.point_id = m.point_id
           LEFT JOIN peak_terrain_features t ON t.peak_id = m.peak_id AND t.point_id = m.point_id
           WHERE m.peak_id = ? AND m.as_of_utc = ? AND m.method = 'M1'
             AND m.relative_index IS NOT NULL AND b.relative_index IS NOT NULL""",
        (peak_id, run[0]),
    ).fetchall()
    ranked = sorted(rows, key=lambda r: (-min(r[1], r[2]), -r[1], r[0]))[:TOP_POINTS]
    top = [{"point_id": r[0], "m1_relative": round(r[1], 3), "b0_relative": round(r[2], 3),
            "both_at_least": round(min(r[1], r[2]), 3), "lat": r[3], "lon": r[4],
            "elev_m": None if r[5] is None else round(r[5]), "aspect_deg": None if r[6] is None else round(r[6]),
            "landform": r[7]} for r in ranked]
    return {"peak_id": peak_id, "as_of_utc": run[0], "data_age_hours": run[1]}, top


def _official(conn: sqlite3.Connection, peak_id: str, as_of: str) -> dict | None:
    row = conn.execute(
        """SELECT a.title, f.date_issued_utc, f.valid_until_utc, f.url, f.owner FROM peak_forecast_areas pfa
           JOIN avcan_areas a ON a.area_id = pfa.area_id
           LEFT JOIN avcan_forecasts f ON f.forecast_id = (
               SELECT forecast_id FROM avcan_forecasts x WHERE x.area_id = pfa.area_id AND x.date_issued_utc <= ?
               ORDER BY x.date_issued_utc DESC LIMIT 1)
           WHERE pfa.peak_id = ?""",
        (as_of, peak_id),
    ).fetchone()
    if row is None:
        return None
    return {"area_title": row[0], "issued_utc": row[1], "valid_until_utc": row[2], "url": row[3], "owner": row[4],
            "valid_at_as_of": bool(row[2] and row[2] > as_of)}


# summarise() below is a list of steps. Each step fills its own fields and says what is missing as a caveat.


def _add_official(s: ConditionsSummary, conn: sqlite3.Connection) -> None:
    s.official_forecast = _official(conn, s.peak_id, s.as_of_utc)
    if s.official_forecast is None:
        n_areas = conn.execute("SELECT COUNT(*) FROM avcan_areas").fetchone()[0]
        if n_areas == 0:
            s.caveats.append("peak not mapped to an Avalanche Canada forecast area yet (run mountain avcan forecasts)")
        else:
            s.caveats.append(f"peak not mapped to an Avalanche Canada forecast area: no summit-grid point lies inside "
                             f"any of the {n_areas} stored forecast areas; check avalanche.ca/forecasts directly")
    elif s.official_forecast["issued_utc"] is None:
        s.caveats.append("no official forecast stored that was issued by this time")
    elif not s.official_forecast["valid_at_as_of"]:
        s.caveats.append("the newest stored official forecast had expired by this time")


def _add_exposure(s: ConditionsSummary, conn: sqlite3.Connection, as_of: datetime) -> None:
    s.exposure_run, s.top_points = _exposure(conn, s.peak_id, s.as_of_utc)
    s.summit_run, s.summit_points = _summit_exposure(conn, s.peak_id, s.as_of_utc)
    run, name = (s.exposure_run, "exposure run") if s.exposure_run else (s.summit_run, "summit-grid exposure run")
    if run is None:
        s.caveats.append("no stored exposure run (B0 and M1) for this peak's routes ending by this time")
        return
    lag_h = (as_of - from_text(run["as_of_utc"])).total_seconds() / 3600
    if lag_h > STALE_AFTER_HOURS:
        s.caveats.append(f"the newest {name} is {lag_h / 24:.1f} days older than this time")


def _add_snowfall(s: ConditionsSummary, wx: list[HourlyWeather], as_of: datetime, lag_h: float) -> None:
    for name, hours in SNOW_WINDOWS.items():
        part = [w for w in wx if w.valid_time > as_of - timedelta(hours=hours) and w.snowfall_cm is not None]
        s.snowfall_hours[name] = len(part)
        s.snowfall_cm[name] = round(sum(w.snowfall_cm for w in part), 1) if part else None
        if (note := gap_note(f"snowfall {name}", [w.valid_time for w in part], as_of, hours, lag_h)):
            s.caveats.append(note)


def _add_wind(s: ConditionsSummary, recent: list[HourlyWeather], as_of: datetime, lag_h: float) -> None:
    winds = [w for w in recent if w.wind_speed_kmh is not None]
    s.wind_hours = len(winds)
    if winds:
        speeds = [w.wind_speed_kmh for w in winds]
        s.wind_max_kmh = round(max(speeds), 1)
        s.wind_mean_kmh = round(sum(speeds) / len(speeds), 1)
        s.hours_above_transport = sum(1 for v in speeds if v > s.transport_threshold_kmh)
        s.wind_prevailing_from_deg, s.wind_direction_agreement = circular_mean_deg(
            [w.wind_from_deg for w in winds if w.wind_from_deg is not None])
    if (note := gap_note("ridge-top wind", [w.valid_time for w in winds], as_of, WIND_WINDOW_HOURS, lag_h)):
        s.caveats.append(note)


def _add_temperature(s: ConditionsSummary, recent: list[HourlyWeather], z_cell: float | None) -> None:
    temps = [t for w in recent if (t := summit_temperature(w, z_cell, s.summit_elev_m)) is not None]
    if temps:
        s.temp_min_c, s.temp_max_c = round(min(temps), 1), round(max(temps), 1)
    else:
        s.caveats.append("no summit-height temperature (needs 2 m and 700 hPa temperature and the summit height)")


def _add_data_age(s: ConditionsSummary, wx: list[HourlyWeather], as_of: datetime) -> None:
    s.stitched_hours = sum(1 for w in wx if w.product == "historical_stitched")
    newest = max((w.issue_time for w in wx if w.issue_time is not None), default=None)
    if newest is None:
        s.caveats.append("only stitched archive weather: issue times unknown, so data age is unknown")
        return
    s.newest_run_utc = to_text(newest)
    s.data_age_hours = round((as_of - newest).total_seconds() / 3600, 1)
    if s.data_age_hours > STALE_AFTER_HOURS:
        s.caveats.append(f"newest model run is {s.data_age_hours:.0f} h old (more than {STALE_AFTER_HOURS:.0f} h)")
    if s.stitched_hours:
        s.caveats.append(f"{s.stitched_hours} of {len(wx)} hours are stitched archive values (issue time unknown)")


def _add_quality_flags(s: ConditionsSummary, conn: sqlite3.Connection, week_start: datetime) -> None:
    flagged = conn.execute(
        """SELECT COUNT(*) FROM forecast_snapshots WHERE cell_id = ? AND quality_flag IS NOT NULL
           AND valid_time_utc > ? AND valid_time_utc <= ?""",
        (s.cell_id, to_text(week_start), s.as_of_utc),
    ).fetchone()[0]
    if flagged:
        s.caveats.append(f"{flagged} stored weather rows in this week carry a quality flag")


def summarise(conn: sqlite3.Connection, peak_id: str, as_of: datetime, params: ExposureParams | None = None) -> ConditionsSummary:
    """Everything known about one peak at ``as_of``. Gaps become caveats, not errors."""
    p = params or ExposureParams()
    as_of = as_utc(as_of)
    if conn.execute("SELECT 1 FROM peaks WHERE peak_id = ?", (peak_id,)).fetchone() is None:
        raise ValueError(f"unknown peak {peak_id!r}")
    s = ConditionsSummary(peak_id=peak_id, as_of_utc=to_text(as_of), transport_threshold_kmh=p.transport_threshold_kmh)
    s.cell_id, z_cell, s.summit_elev_m, s.cell_source = _peak_cell(conn, peak_id, p.model)
    _add_official(s, conn)
    _add_exposure(s, conn, as_of)

    if s.cell_id is None:
        s.caveats.append("no weather cell for this peak (run mountain weather cells)")
        return s
    if s.cell_source == "highest route point":
        s.caveats.append("no summit point: weather is from the cell of the highest route point")
    week_start = as_of - timedelta(hours=max(SNOW_WINDOWS.values()))
    wx = best_available_weather(conn, s.cell_id, week_start, as_of, as_of, True, p.publication_lag_hours, "700hPa")
    if not wx:
        s.caveats.append("no weather known by this time for this peak's cell")
        return s
    recent = [w for w in wx if w.valid_time > as_of - timedelta(hours=WIND_WINDOW_HOURS)]
    _add_snowfall(s, wx, as_of, p.publication_lag_hours)
    _add_wind(s, recent, as_of, p.publication_lag_hours)
    _add_temperature(s, recent, z_cell)
    _add_data_age(s, wx, as_of)
    _add_quality_flags(s, conn, week_start)
    return s


def hourly(conn: sqlite3.Connection, peak_id: str, as_of: datetime, hours: int = WIND_WINDOW_HOURS,
           params: ExposureParams | None = None) -> list[dict]:
    """The hours behind the summary, for a chart: ridge-top wind, snowfall and summit temperature, known by ``as_of``."""
    p = params or ExposureParams()
    as_of = as_utc(as_of)
    cell, z_cell, z_summit, _ = _peak_cell(conn, peak_id, p.model)
    if cell is None:
        return []
    wx = best_available_weather(conn, cell, as_of - timedelta(hours=hours), as_of, as_of, True,
                                p.publication_lag_hours, "700hPa")
    return [{"valid_utc": to_text(w.valid_time), "wind_700_kmh": w.wind_speed_kmh, "wind_from_deg": w.wind_from_deg,
             "snowfall_cm": w.snowfall_cm, "summit_temp_c": summit_temperature(w, z_cell, z_summit),
             "product": w.product, "issue_utc": to_text(w.issue_time) if w.issue_time else None} for w in wx]


def render(s: ConditionsSummary) -> str:
    """Terminal text."""
    def v(x, unit=""):
        return "-" if x is None else f"{x}{unit}"

    lines = [f"conditions summary: {s.peak_id} as of {s.as_of_utc} ({s.method_version})"]
    lines.append(f"  weather cell {v(s.cell_id)} ({s.cell_source or 'none'}); newest model run {v(s.newest_run_utc)}, "
                 f"data age {v(s.data_age_hours, ' h')}")
    lines.append("  model snowfall: " + ", ".join(f"{k} {v(s.snowfall_cm.get(k), ' cm')}" for k in SNOW_WINDOWS))
    lines.append(f"  ridge-top (700 hPa) wind, last {WIND_WINDOW_HOURS} h: max {v(s.wind_max_kmh, ' km/h')}, "
                 f"mean {v(s.wind_mean_kmh, ' km/h')}, prevailing from {v(s.wind_prevailing_from_deg, ' deg')} "
                 f"(agreement {s.wind_direction_agreement:.2f}); {s.hours_above_transport} h above "
                 f"{s.transport_threshold_kmh:.0f} km/h")
    lines.append(f"  summit-height temperature, last {WIND_WINDOW_HOURS} h: {v(s.temp_min_c, ' C')} to {v(s.temp_max_c, ' C')}")
    if s.exposure_run:
        lines.append(f"  exposure run {s.exposure_run['route_id']} as of {s.exposure_run['as_of_utc']}: top points where "
                     "B0 and M1 agree (relative exposure to potential wind loading, 0-1):")
        for t in s.top_points:
            lines.append(f"    km {t['km_along']:6.2f}  M1 {t['m1_relative']:.2f}  B0 {t['b0_relative']:.2f}")
    if s.summit_run:
        lines.append(f"  summit-grid exposure run as of {s.summit_run['as_of_utc']}: top points where B0 and M1 agree "
                     "(rank within the summit grid, 0-1):")
        for t in s.summit_points:
            lines.append(f"    point {t['point_id']:3d}  {v(t['elev_m'], ' m')}  aspect {v(t['aspect_deg'], ' deg')}  "
                         f"M1 {t['m1_relative']:.2f}  B0 {t['b0_relative']:.2f}")
    f = s.official_forecast
    if f and f["issued_utc"]:
        lines.append(f"  official forecast: {f['area_title']}, issued {f['issued_utc']} by {f['owner']}: {f['url']}")
    elif f:
        lines.append(f"  official forecast area: {f['area_title']} (no forecast stored for this time)")
    for c in s.caveats:
        lines.append(f"  caveat: {c}")
    lines.append("  Model data and research output only. Read the official Avalanche Canada forecast: https://avalanche.ca/forecasts")
    return "\n".join(lines)
