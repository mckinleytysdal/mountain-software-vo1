"""Summit-height forecasts from four global models, side by side (P6-07a, D79).

What meteoblue's "multimodel" and Mountain-Forecast's summit/mid/base tables show, rebuilt from
open data: Open-Meteo serves ECMWF IFS, GFS, ICON and GEM on pressure levels. A pressure level
is a surface of equal air pressure whose height the model also gives (the geopotential height),
so a summit's temperature and wind can be read off by interpolating in height between the two
levels around it: 700 hPa sits near 2,850 m here and 600 hPa near 4,000 m, which brackets every
11,000er.

- Temperature: linear in height between the bracketing levels.
- Wind: the u and v components (east and north) are interpolated, then turned back into a
  speed and a direction, so 350 deg and 10 deg average to north, not south.
- Freezing level: the lowest height where the level temperatures cross 0 C, from the same
  profile, for every model (ECMWF and GEM do not publish one through this API). Below the 850
  hPa level or above 500 hPa it is reported as out of range, not guessed.
- Spread: the range across the four models at each hour. A wide range means the models
  disagree; it is a measure of forecast uncertainty, not of conditions on the mountain.

Nothing here is downscaled to terrain: a model's free-air value at summit height is not the
wind on a lee slope or in a gully.
"""

from __future__ import annotations

import math
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import median
from typing import Any

from ..geo import wind_to_uv
from .openmeteo import (
    FORECAST_URL,
    UNIT_PARAMS,
    BadTimestamps,
    Fetcher,
    OpenMeteoError,
    ResponseError,
    UnitMismatch,
    call_with_retry,
    http_fetcher,
    parse_time_utc,
    save_raw,
    utc_iso,
)

METHOD_VERSION = "multimodel-v1"
SOURCE_ID = "open_meteo_multimodel"
MODELS = ("ecmwf_ifs025", "gfs_seamless", "icon_seamless", "gem_seamless")
MODEL_LABELS = {"ecmwf_ifs025": "ECMWF IFS", "gfs_seamless": "GFS", "icon_seamless": "ICON", "gem_seamless": "GEM"}
LEVELS = (850, 700, 600, 500)
LEVEL_VARS = ("temperature", "wind_speed", "wind_direction", "geopotential_height")
SURFACE_VARS = ("snowfall", "precipitation", "freezing_level_height")
UNITS = {"temperature": "°C", "wind_speed": "km/h", "wind_direction": "°", "geopotential_height": "m",
         "snowfall": "cm", "precipitation": "mm", "freezing_level_height": "m"}
FORECAST_DAYS = 3
BATCH = 10  # peaks per request


@dataclass
class Report:
    rows_written: int = 0
    requests: int = 0
    peaks: int = 0
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def hourly_vars() -> list[str]:
    return [f"{v}_{lvl}hPa" for lvl in LEVELS for v in LEVEL_VARS] + list(SURFACE_VARS)


def params_for(lats: list[float], lons: list[float]) -> dict[str, Any]:
    return {
        "latitude": ",".join(f"{v:.5f}" for v in lats),
        "longitude": ",".join(f"{v:.5f}" for v in lons),
        "hourly": ",".join(hourly_vars()),
        "models": ",".join(MODELS),
        "forecast_days": FORECAST_DAYS,
        **UNIT_PARAMS,
    }


# --- profile maths ------------------------------------------------------------------------------

@dataclass(frozen=True)
class Level:
    hpa: int
    height_m: float
    temperature_c: float | None
    wind_kmh: float | None
    wind_from_deg: float | None


def _from_uv(u: float, v: float) -> tuple[float, float]:
    speed = math.hypot(u, v)
    return speed, (math.degrees(math.atan2(-u, -v)) + 360.0) % 360.0


def _bracket(levels: list[Level], z: float) -> tuple[Level, Level, float] | None:
    ls = sorted((lv for lv in levels if lv.height_m is not None), key=lambda lv: lv.height_m)
    for lo, hi in zip(ls, ls[1:], strict=False):
        if lo.height_m <= z <= hi.height_m and hi.height_m > lo.height_m:
            return lo, hi, (z - lo.height_m) / (hi.height_m - lo.height_m)
    return None


def at_height(levels: list[Level], z: float) -> tuple[float | None, float | None, float | None]:
    """(temperature C, wind km/h, wind from deg) at height ``z``; None outside the levels."""
    b = _bracket(levels, z)
    if b is None:
        return None, None, None
    lo, hi, f = b
    t = None
    if lo.temperature_c is not None and hi.temperature_c is not None:
        t = lo.temperature_c + f * (hi.temperature_c - lo.temperature_c)
    w = d = None
    if None not in (lo.wind_kmh, lo.wind_from_deg, hi.wind_kmh, hi.wind_from_deg):
        u1, v1 = wind_to_uv(lo.wind_kmh, lo.wind_from_deg)
        u2, v2 = wind_to_uv(hi.wind_kmh, hi.wind_from_deg)
        w, d = _from_uv(u1 + f * (u2 - u1), v1 + f * (v2 - v1))
    return t, w, d


def freezing_level(levels: list[Level]) -> tuple[float | None, str]:
    """Lowest 0 C crossing in the profile, by linear interpolation; with a note when out of range."""
    ls = sorted((lv for lv in levels if lv.height_m is not None and lv.temperature_c is not None),
                key=lambda lv: lv.height_m)
    if not ls:
        return None, "no profile"
    if ls[0].temperature_c <= 0:
        return None, f"below {ls[0].height_m:.0f} m (850 hPa already below 0 C)"
    for lo, hi in zip(ls, ls[1:], strict=False):
        if lo.temperature_c > 0 >= hi.temperature_c:
            f = lo.temperature_c / (lo.temperature_c - hi.temperature_c)
            return lo.height_m + f * (hi.height_m - lo.height_m), "from levels"
    return None, f"above {ls[-1].height_m:.0f} m"


# --- collection ---------------------------------------------------------------------------------

@dataclass(frozen=True)
class PeakRows:
    """One peak's values, checked and ready to store (still without the fetch id)."""

    peak_id: str
    levels: list[tuple]  # model, valid time, hPa, height, temperature, wind speed, wind from
    surface: list[tuple]  # model, valid time, snowfall, precipitation, freezing level


def _check_units(loc: dict[str, Any]) -> None:
    """Refuse values in other units than we asked for: a Fahrenheit profile would look plausible.

    A model that does not publish a variable reports its unit as "undefined"; that is not a mismatch.
    """
    reported = loc.get("hourly_units") or {}
    for var in hourly_vars():
        expected = UNITS[var.rsplit("_", 1)[0] if var.endswith("hPa") else var]
        for m in MODELS:
            got = reported.get(f"{var}_{m}", expected)
            if got not in (expected, "undefined"):
                raise UnitMismatch(f"{var} from {m}: expected unit {expected!r}, got {got!r}")


def parse_peak(peak_id: str, loc: dict[str, Any]) -> PeakRows:
    """Check one location of the response. ``ResponseError`` when it cannot be trusted."""
    if loc.get("utc_offset_seconds", 0) != 0:
        raise BadTimestamps(f"response not in UTC: offset {loc['utc_offset_seconds']} s")
    hourly = loc.get("hourly")
    if not isinstance(hourly, dict) or not isinstance(hourly.get("time"), list):
        raise ResponseError("response has no hourly block")
    _check_units(loc)
    times = [utc_iso(parse_time_utc(t)) for t in hourly["time"]]

    def column(name: str) -> list[float | None]:
        """One variable, a value per hour. A variable the model does not publish is all None."""
        values = hourly.get(name)
        if values is None:
            return [None] * len(times)
        if len(values) != len(times):
            raise ResponseError(f"{name}: {len(values)} values for {len(times)} times")
        for v in values:
            if v is not None and not isinstance(v, (int, float)):
                raise ResponseError(f"{name}: non-numeric value {v!r}")
        return values

    levels, surface = [], []
    for m in MODELS:
        by_level = {lvl: [column(f"{v}_{lvl}hPa_{m}") for v in LEVEL_VARS] for lvl in LEVELS}
        snow, precip, freezing = (column(f"{v}_{m}") for v in SURFACE_VARS)
        for i, t in enumerate(times):
            for lvl, (temperature, speed, wind_from, height) in by_level.items():
                if height[i] is not None:  # without its height a level cannot be placed in the profile
                    levels.append((m, t, lvl, height[i], temperature[i], speed[i], wind_from[i]))
            surface.append((m, t, snow[i], precip[i], freezing[i]))
    return PeakRows(peak_id, levels, surface)


def store_peak(conn: sqlite3.Connection, fetch_id: int, peak: PeakRows) -> int:
    """Write one peak's rows. Returns how many."""
    conn.executemany(
        """INSERT INTO mm_levels (fetch_id, peak_id, model, valid_time_utc, level_hpa, height_m, temperature_c,
               wind_kmh, wind_from_deg) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [(fetch_id, peak.peak_id, *row) for row in peak.levels])
    conn.executemany(
        """INSERT INTO mm_surface (fetch_id, peak_id, model, valid_time_utc, snowfall_cm, precipitation_mm,
               freezing_level_provider_m) VALUES (?, ?, ?, ?, ?, ?, ?)""",
        [(fetch_id, peak.peak_id, *row) for row in peak.surface])
    return len(peak.levels) + len(peak.surface)


def _read_batch(peak_ids: list[str], locations: list[Any], errors: list[str]) -> list[PeakRows]:
    """The peaks of one response that could be read. The others are described in ``errors``."""
    good = []
    for peak_id, loc in zip(peak_ids, locations, strict=True):
        try:
            good.append(parse_peak(peak_id, loc))
        except (ValueError, TypeError, AttributeError) as exc:
            errors.append(f"{peak_id}: {type(exc).__name__}: {exc}")
    return good


def collect(conn: sqlite3.Connection, fetch: Fetcher | None = None, raw_dir: Path = Path("data/raw"),
            peak_ids: list[str] | None = None, report: Report | None = None,
            sleep: Callable[[float], None] | None = None, now: datetime | None = None) -> Report:
    """One fetch of every loaded peak (or ``peak_ids``), ``BATCH`` peaks per request.

    A peak we cannot read costs that peak. When the service itself fails, the batches already
    stored stay and the rest is left for the next run.
    """
    rep = report if report is not None else Report()
    fetch = fetch or http_fetcher()
    now = now or datetime.now(UTC)
    rows = conn.execute("SELECT peak_id, summit_lat, summit_lon FROM peaks WHERE summit_lat IS NOT NULL "
                        "ORDER BY peak_id").fetchall()
    if peak_ids:
        rows = [r for r in rows if r[0] in set(peak_ids)]
    if not rows:
        rep.notes.append("no peaks with a summit point")
        return rep
    for start in range(0, len(rows), BATCH):
        batch = rows[start:start + BATCH]
        params = params_for([r[1] for r in batch], [r[2] for r in batch])
        try:
            status, body = call_with_retry(fetch, FORECAST_URL, params, sleep=sleep or time.sleep)
        except OpenMeteoError as exc:
            rep.errors.append(f"stopped at {batch[0][0]}, {len(rows) - start} peaks not fetched: {exc}")
            break
        rep.requests += 1
        raw_path, digest = save_raw(raw_dir, "multimodel", FORECAST_URL, params, status, body)
        locations = body if isinstance(body, list) else [body]
        if len(locations) != len(batch):
            rep.errors.append(f"batch at {batch[0][0]}: {len(locations)} locations for {len(batch)} peaks")
            continue
        peaks = _read_batch([r[0] for r in batch], locations, rep.errors)
        if not peaks:
            continue
        with conn:
            cur = conn.execute(
                """INSERT INTO mm_fetches (fetched_utc, models, n_locations, raw_path, raw_sha256, method_version)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (utc_iso(now), ",".join(MODELS), len(peaks), str(raw_path), digest, METHOD_VERSION))
            for peak in peaks:
                rep.rows_written += store_peak(conn, cur.lastrowid, peak)
                rep.peaks += 1
    rep.notes.append(f"{rep.peaks} peaks, {len(MODELS)} models, {rep.requests} requests")
    return rep


# --- reading ------------------------------------------------------------------------------------

@dataclass
class ModelHour:
    model: str
    temperature_c: float | None
    wind_kmh: float | None
    wind_from_deg: float | None
    freezing_level_m: float | None
    freezing_note: str
    snowfall_cm: float | None


@dataclass
class Hour:
    valid_time_utc: str
    models: list[ModelHour]

    def spread(self, attr: str) -> tuple[float, float, float] | None:
        vals = [getattr(m, attr) for m in self.models if getattr(m, attr) is not None]
        return (min(vals), median(vals), max(vals)) if vals else None


def table(conn: sqlite3.Connection, peak_id: str, elev_m: float | None = None, start: datetime | None = None,
          hours: int = 48) -> tuple[list[Hour], dict]:
    """Every model's value at ``elev_m`` (default: the peak's stored height) for the next ``hours``."""
    peak = conn.execute("SELECT name, published_elev_m FROM peaks WHERE peak_id = ?", (peak_id,)).fetchone()
    if peak is None:
        raise KeyError(f"unknown peak {peak_id}")
    z = float(elev_m if elev_m is not None else peak[1])
    fid_row = conn.execute("""SELECT MAX(s.fetch_id) FROM mm_surface s WHERE s.peak_id = ?""", (peak_id,)).fetchone()
    if fid_row[0] is None:
        return [], {"peak": peak[0], "elev_m": z, "fetched_utc": None}
    fid = fid_row[0]
    fetched = conn.execute("SELECT fetched_utc FROM mm_fetches WHERE fetch_id = ?", (fid,)).fetchone()[0]
    start = start or datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    lo, hi = utc_iso(start), utc_iso(start + timedelta(hours=hours))
    levels: dict[tuple[str, str], list[Level]] = {}
    for m, t, hpa, hgt, tc, w, d in conn.execute(
            """SELECT model, valid_time_utc, level_hpa, height_m, temperature_c, wind_kmh, wind_from_deg FROM mm_levels
               WHERE fetch_id = ? AND peak_id = ? AND valid_time_utc >= ? AND valid_time_utc < ?""", (fid, peak_id, lo, hi)):
        levels.setdefault((t, m), []).append(Level(hpa, hgt, tc, w, d))
    snow = {(t, m): s for m, t, s in conn.execute(
        "SELECT model, valid_time_utc, snowfall_cm FROM mm_surface WHERE fetch_id = ? AND peak_id = ? "
        "AND valid_time_utc >= ? AND valid_time_utc < ?", (fid, peak_id, lo, hi))}
    out = []
    for t in sorted({t for t, _ in levels}):
        hour = Hour(t, [])
        for m in MODELS:
            lv = levels.get((t, m))
            if not lv:
                continue
            tc, w, d = at_height(lv, z)
            fz, note = freezing_level(lv)
            hour.models.append(ModelHour(m, tc, w, d, fz, note, snow.get((t, m))))
        out.append(hour)
    return out, {"peak": peak[0], "elev_m": z, "fetched_utc": fetched}


def meteogram_rows(hours: list[Hour]) -> list[dict]:
    """One row per hour and model for the Peak page meteogram (P6-07b): values at summit height,
    freezing level, hourly and running total snowfall per model. A model's running total starts at
    the first hour shown; a missing hour adds nothing."""
    totals: dict[str, float] = {}
    rows = []
    for h in hours:
        for m in h.models:
            totals[m.model] = totals.get(m.model, 0.0) + (m.snowfall_cm or 0.0)
            rows.append({"valid_utc": h.valid_time_utc, "model": MODEL_LABELS[m.model],
                         "temperature_c": m.temperature_c, "wind_kmh": m.wind_kmh, "wind_from_deg": m.wind_from_deg,
                         "wind_from": compass(m.wind_from_deg), "freezing_level_m": m.freezing_level_m,
                         "freezing_note": m.freezing_note, "snowfall_cm": m.snowfall_cm,
                         "snowfall_total_cm": round(totals[m.model], 2)})
    return rows


def freezing_gaps(rows: list[dict]) -> str:
    """One sentence on the freezing level for the meteogram caption: where it is known, and how many
    model-hours have it out of the models' range (below the lowest or above the highest level)."""
    below = [r for r in rows if r["freezing_level_m"] is None and r["freezing_note"].startswith("below")]
    above = [r for r in rows if r["freezing_level_m"] is None and r["freezing_note"].startswith("above")]
    known = len(rows) - len(below) - len(above)
    parts = [f"Freezing level known for {known} of {len(rows)} model-hours"
             + ("; dashed line: the summit." if known else ", so no freezing-level chart is drawn.")]
    if below:
        hs = [float(r["freezing_note"].split()[1]) for r in below]
        parts.append(f"In {len(below)} it is below the lowest level the model gives ({min(hs):.0f} to {max(hs):.0f} m), "
                     "so it is left out, not guessed.")
    if above:
        parts.append(f"In {len(above)} it is above the highest level, so it is left out.")
    return " ".join(parts)


def profile(conn: sqlite3.Connection, peak_id: str, valid_time_utc: str) -> list[dict]:
    """Temperature and wind on each pressure level, per model, at one hour of the newest fetch
    (a sounding-style profile, P6-07b). Heights are each model's own level heights."""
    fid = conn.execute("SELECT MAX(fetch_id) FROM mm_levels WHERE peak_id = ?", (peak_id,)).fetchone()[0]
    if fid is None:
        return []
    return [{"model": MODEL_LABELS[m], "level_hpa": hpa, "height_m": hgt, "temperature_c": tc, "wind_kmh": w,
             "wind_from_deg": d, "wind_from": compass(d)}
            for m, hpa, hgt, tc, w, d in conn.execute(
                """SELECT model, level_hpa, height_m, temperature_c, wind_kmh, wind_from_deg FROM mm_levels
                   WHERE fetch_id = ? AND peak_id = ? AND valid_time_utc = ? ORDER BY model, height_m""",
                (fid, peak_id, valid_time_utc))]


def compass(deg: float | None) -> str:
    if deg is None:
        return "-"
    return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][int(((deg % 360) + 22.5) // 45) % 8]


def format_table(hours: list[Hour], meta: dict, every: int = 3) -> str:
    if not hours:
        return f"{meta['peak']}: no multi-model forecast stored (run mountain weather summit-models)"
    head = (f"{meta['peak']} at {meta['elev_m']:.0f} m, models fetched {meta['fetched_utc']} "
            f"(free-air values at summit height, not slope conditions)")
    cols = "  ".join(f"{MODEL_LABELS[m]:>16}" for m in MODELS)
    lines = [head, f"{'UTC':16}  {cols}  {'temp range':>11}  {'wind range':>11}  {'0C level':>9}"]
    for hour in hours[::every]:
        by = {mh.model: mh for mh in hour.models}
        cells = []
        for m in MODELS:
            mh = by.get(m)
            if mh is None or mh.temperature_c is None:
                cells.append(f"{'-':>16}")
            else:
                cells.append(f"{mh.temperature_c:5.0f}C {mh.wind_kmh:3.0f} {compass(mh.wind_from_deg):>2}".rjust(16))
        ts, ws, fz = hour.spread("temperature_c"), hour.spread("wind_kmh"), hour.spread("freezing_level_m")
        tr = f"{ts[0]:.0f} to {ts[2]:.0f}" if ts else "-"
        wr = f"{ws[0]:.0f} to {ws[2]:.0f}" if ws else "-"
        if fz:
            fr = f"{fz[1]:.0f} m"
        else:
            words = {mh.freezing_note.split()[0] for mh in hour.models}
            hts = [float(mh.freezing_note.split()[1]) for mh in hour.models if mh.freezing_note.split()[0] in ("below", "above")]
            fr = (f"<{max(hts):.0f} m" if words == {"below"} else f">{min(hts):.0f} m" if words == {"above"} else "-")
        lines.append(f"{hour.valid_time_utc[:16]:16}  {'  '.join(cells)}  {tr:>11}  {wr:>11}  {fr:>9}")
    lines.append("wind in km/h, direction it blows from; ranges are min to max across the models; "
                 "0C level is the median of the models that have one")
    return "\n".join(lines)

