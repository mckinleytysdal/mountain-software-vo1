"""Check model weather against real weather stations.

A weather model is a guess; a station is a measurement at one spot. Before
trusting model wind on the peaks, compare it with stations near them,
especially ridge-top stations, which feel the same wind that moves snow.

Source: Avalanche Canada's public weather API (no key needed), which relays
Parks Canada and Kananaskis Country stations. Terms: Avalanche Canada's terms
of use do not allow reproducing their material without consent. So raw
station data stays in git-ignored ``data/raw/`` and the database; only
summary statistics (bias, error, correlation) are published.
"""

from __future__ import annotations

import json
import math
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np

from ..geo import angular_difference_deg
from ..net import with_retry
from ..times import from_text, to_text
from ..weather import collector as col
from ..weather import openmeteo as om

AVCAN_BASE = "https://weather.prod.avalanche.ca"
MAX_DAYS_PER_REQUEST = 31

# Stations chosen per region (see docs/stations.md for the search and why).
STATIONS = [
    {"station_id": 111, "name": "Bosworth Upper", "region_id": "lake_louise", "role": "ridge-top wind and temperature"},
    {"station_id": 129, "name": "Tangle Ridge", "region_id": "icefield", "role": "ridge-top wind and temperature"},
    {"station_id": 1, "name": "Burstall Pass", "region_id": "burstall", "role": "on-site wind, temperature, snow depth"},
]

METHOD_VERSION = "station-compare-v1"
SOURCE_ID = "avcan_stations"
COLLECT_DAYS = 7


def _fetch_json(url: str, params: dict[str, Any] | None = None, timeout_s: float = 60.0) -> Any:
    import requests

    def call() -> Any:
        r = requests.get(url, params=params, timeout=timeout_s, headers={"User-Agent": "mountain-software research"})
        r.raise_for_status()
        return r.json()

    return with_retry(call, url)


def station_metadata(fetch_json: Callable[..., Any] = _fetch_json) -> dict[int, dict]:
    """Every station the network lists, by its id."""
    return {s["stationId"]: s for s in fetch_json(f"{AVCAN_BASE}/stations") if s.get("stationId") is not None}


def parse_measurement_time(text: str) -> datetime:
    """AvCan times look like '2026-11-08T03:00:00Z' (UTC)."""
    return from_text(text)


# API field -> station_obs column, in the order the rows are written.
MEASURED = {
    "airTempAvg": "air_temp_c", "windSpeedAvg": "wind_speed_kmh", "windDirAvg": "wind_from_deg",
    "windSpeedGust": "wind_gust_kmh", "relativeHumidity": "rel_humidity", "snowHeight": "snow_height_cm",
}


def _number(m: dict, key: str) -> float | int | None:
    """A measured value; None when the sensor gave none. SQLite would store text like 'n/a' as it is."""
    v = m.get(key)
    if v is None or (isinstance(v, (int, float)) and not isinstance(v, bool)):
        return v
    raise ValueError(f"{key} is not a number: {v!r}")


def parse_measurements(station_id: int, body: Any) -> tuple[list[tuple], list[str]]:
    """Database rows from one response, and what was wrong with the hours that could not be read."""
    if not isinstance(body, list):
        raise ValueError(f"expected a list of measurements, got {type(body).__name__}")
    rows, bad = [], []
    for m in body:
        try:
            t = parse_measurement_time(m["measurementDateTime"])
            rows.append((station_id, to_text(t), *(_number(m, key) for key in MEASURED)))
        except (ValueError, KeyError, TypeError) as exc:
            bad.append(f"{type(exc).__name__}: {exc}")
    return rows, bad


def store_station(conn: sqlite3.Connection, meta: dict) -> None:
    with conn:
        conn.execute(
            """INSERT INTO stations (station_id, network, name, lat, lon, elev_m, source, external_id)
               VALUES (?, 'avalanche_canada', ?, ?, ?, ?, ?, ?)
               ON CONFLICT(station_id) DO UPDATE SET name = excluded.name, lat = excluded.lat, lon = excluded.lon,
               elev_m = excluded.elev_m, source = excluded.source, external_id = excluded.external_id""",
            (meta["stationId"], meta["name"], meta["latitude"], meta["longitude"], meta.get("elevation"),
             meta.get("source"), meta.get("externalId")),
        )


def fetch_measurements(
    conn: sqlite3.Connection,
    station_id: int,
    start: date,
    end: date,
    raw_dir: Path = Path("data/raw"),
    fetch_json: Callable[..., Any] = _fetch_json,
    sleep: Callable[[float], None] = time.sleep,
    errors: list[str] | None = None,
) -> int:
    """Download hourly measurements in chunks of up to 31 days and upsert them.

    An hour that cannot be read is left out and described in ``errors``.
    """
    n = 0
    day = start
    while day <= end:
        chunk_end = min(end, day + timedelta(days=MAX_DAYS_PER_REQUEST - 1))
        params = {"fromDate": f"{day.isoformat()}T00:00:00Z", "toDate": f"{chunk_end.isoformat()}T23:00:00Z"}
        body = fetch_json(f"{AVCAN_BASE}/stations/{station_id}/measurements", params)
        folder = raw_dir / "avcan" / str(station_id)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{day.isoformat()}_{chunk_end.isoformat()}.json").write_text(json.dumps(body), encoding="utf-8")
        rows, bad = parse_measurements(station_id, body)
        if bad and errors is not None:
            errors.append(f"station {station_id}: {len(bad)} of {len(body)} measurements not read, first: {bad[0]}")
        with conn:
            conn.executemany(
                """INSERT INTO station_obs (station_id, valid_time_utc, air_temp_c, wind_speed_kmh, wind_from_deg,
                    wind_gust_kmh, rel_humidity, snow_height_cm) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(station_id, valid_time_utc) DO UPDATE SET air_temp_c = excluded.air_temp_c,
                    wind_speed_kmh = excluded.wind_speed_kmh, wind_from_deg = excluded.wind_from_deg,
                    wind_gust_kmh = excluded.wind_gust_kmh, rel_humidity = excluded.rel_humidity,
                    snow_height_cm = excluded.snow_height_cm""",
                rows,
            )
        n += len(rows)
        day = chunk_end + timedelta(days=1)
        sleep(1.0)
    return n


@dataclass
class Report:
    rows_written: int = 0
    stations: int = 0
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def collect(
    conn: sqlite3.Connection,
    fetch_json: Callable[..., Any] | None = None,
    days: int = COLLECT_DAYS,
    now: datetime | None = None,
    raw_dir: Path = Path("data/raw"),
    sleep: Callable[[float], None] | None = None,
    report: Report | None = None,
    log_run: bool = True,
) -> Report:
    """Routine collection: the last ``days`` days of hourly measurements for every station in STATIONS.

    One station failing is recorded and the others still run (the run is then
    partial). Upserts on (station_id, valid_time_utc), so a rerun adds no
    rows. Writes one ``source_runs`` row unless ``log_run`` is False.
    """
    report = report if report is not None else Report()
    fetch_json = fetch_json or _fetch_json
    sleep = sleep or time.sleep
    if not log_run:
        return _collect(conn, fetch_json, days, now, raw_dir, sleep, report)
    from ..health.sources import logged_run

    with logged_run(conn, SOURCE_ID, f"stations collect, last {days} days") as run:
        _collect(conn, fetch_json, days, now, raw_dir, sleep, run.track(report))
    return report


def _collect(conn, fetch_json, days, now, raw_dir, sleep, report: Report) -> Report:
    end = (now or datetime.now(UTC)).astimezone(UTC).date()
    start = end - timedelta(days=days - 1)
    meta = station_metadata(fetch_json)
    for s in STATIONS:
        sid = s["station_id"]
        if sid not in meta:
            report.errors.append(f"station {sid} ({s['name']}) is not in the station list any more")
            continue
        try:
            store_station(conn, meta[sid])
            report.rows_written += fetch_measurements(conn, sid, start, end, raw_dir, fetch_json, sleep,
                                                        report.errors)
            report.stations += 1
        except Exception as exc:  # one station down never stops the others
            report.errors.append(f"station {sid} ({s['name']}): {type(exc).__name__}: {exc}")
    return report


def freshness(conn: sqlite3.Connection, now_utc: datetime) -> list[dict]:
    """Newest measurement per chosen station, with its age in hours and the rows of the last 7 days."""
    since = to_text(now_utc - timedelta(days=COLLECT_DAYS))
    out = []
    for s in STATIONS:
        newest, recent = conn.execute(
            "SELECT MAX(valid_time_utc), SUM(valid_time_utc >= ?) FROM station_obs WHERE station_id = ?",
            (since, s["station_id"]),
        ).fetchone()
        age = None if newest is None else round((now_utc - parse_measurement_time(newest)).total_seconds() / 3600, 1)
        out.append({**s, "newest_utc": newest, "age_hours": age, "rows_7d": recent or 0})
    return out


def station_cell(
    conn: sqlite3.Connection,
    station_id: int,
    fetch: om.Fetcher,
    raw_dir: Path = Path("data/raw"),
    model: str = om.MODEL,
) -> col.Cell:
    """Find (and remember) the model cell that contains a station."""
    row = conn.execute(
        """SELECT wc.cell_id, wc.grid_lat, wc.grid_lon FROM station_cells sc JOIN weather_cells wc USING (cell_id)
           WHERE sc.station_id = ? AND sc.model = ?""",
        (station_id, model),
    ).fetchone()
    if row:
        return col.Cell(row[0], row[1], row[2])
    st = conn.execute("SELECT lat, lon FROM stations WHERE station_id = ?", (station_id,)).fetchone()
    params = {
        "latitude": f"{st[0]:.6f}", "longitude": f"{st[1]:.6f}", "elevation": "nan", "hourly": "temperature_2m",
        "models": model, "forecast_hours": 1, **om.CELL_PARAMS, **om.UNIT_PARAMS,
    }
    status, body = om.call_with_retry(fetch, om.FORECAST_URL, params)
    om.save_raw(raw_dir, "cell_discovery", om.FORECAST_URL, params, status, body)
    s = om.parse_location(om.as_location_list(body)[0], ["temperature_2m"])
    with conn:
        cell_id = col.get_or_create_cell(conn, model, s.grid_lat, s.grid_lon, s.elevation_m)
        conn.execute(
            "INSERT INTO station_cells (station_id, model, cell_id) VALUES (?, ?, ?)", (station_id, model, cell_id)
        )
    return col.Cell(cell_id, round(s.grid_lat, 6), round(s.grid_lon, 6))


@dataclass
class Comparison:
    station_id: int
    variable: str
    model_variable: str
    n: int
    bias: float | None
    mae: float | None
    rmse: float | None
    corr: float | None
    station_mean: float | None
    model_mean: float | None
    note: str = ""
    # For wind speed rows: hours at or above the transport threshold.
    station_hours_over: int | None = None
    model_hours_over: int | None = None
    both_hours_over: int | None = None


def _stats(obs: list[float], mod: list[float]) -> tuple:
    a, b = np.array(obs, float), np.array(mod, float)
    d = b - a
    corr = float(np.corrcoef(a, b)[0, 1]) if len(a) > 2 and a.std() > 0 and b.std() > 0 else None
    return float(d.mean()), float(np.abs(d).mean()), float(math.sqrt((d**2).mean())), corr, float(a.mean()), float(b.mean())


def compare(
    conn: sqlite3.Connection,
    station_id: int,
    start: datetime,
    end: datetime,
    product: str = "historical_stitched",
    model: str = om.MODEL,
    cell_id: int | None = None,
    threshold_kmh: float = 25.0,
) -> list[Comparison]:
    """Station vs model statistics for wind speed, wind direction and temperature.

    Pairs are matched on the same UTC hour. Direction is compared only when
    the station wind is at least 10 km/h (calm directions are noise), using
    the circular difference. Bias = model minus station.
    """
    cell = cell_id
    if cell is None:
        cell = conn.execute(
            "SELECT cell_id FROM station_cells WHERE station_id = ? AND model = ?", (station_id, model)
        ).fetchone()[0]
    rows = conn.execute(
        """SELECT s.air_temp_c, s.wind_speed_kmh, s.wind_from_deg,
                  f.temperature_2m_c, f.wind_speed_10m_kmh, f.wind_direction_10m_deg,
                  f.wind_speed_700hpa_kmh, f.wind_direction_700hpa_deg, f.temperature_700hpa_c,
                  f.geopotential_height_700hpa_m
           FROM station_obs s JOIN forecast_snapshots f
             ON f.valid_time_utc = s.valid_time_utc AND f.cell_id = ? AND f.product = ? AND f.model = ?
           WHERE s.station_id = ? AND s.valid_time_utc >= ? AND s.valid_time_utc <= ?""",
        (cell, product, model, station_id, start.strftime("%Y-%m-%dT%H:%M:%SZ"), end.strftime("%Y-%m-%dT%H:%M:%SZ")),
    ).fetchall()
    from ..exposure.index import HourlyWeather, blend_for_height

    z_station = conn.execute("SELECT elev_m FROM stations WHERE station_id = ?", (station_id,)).fetchone()[0]
    z_cell = conn.execute("SELECT model_elev_m FROM weather_cells WHERE cell_id = ?", (cell,)).fetchone()[0]
    blended = []
    for r in rows:
        w = HourlyWeather(datetime.min, None, None, None, product, None, r[4], r[5], r[6], r[7], r[9])
        b = blend_for_height([w], z_station, z_cell)[0]
        blended.append((b.wind_speed_kmh, b.wind_from_deg))
    rows = [tuple(r) + bl for r, bl in zip(rows, blended)]  # index 10 = blend speed, 11 = blend direction
    out = []
    pairs = {
        ("wind_speed_kmh", "wind_speed_10m_kmh"): (1, 4),
        ("wind_speed_kmh", "wind_speed_700hpa_kmh"): (1, 6),
        ("wind_speed_kmh", "blend_by_height_kmh"): (1, 10),
        ("air_temp_c", "temperature_2m_c"): (0, 3),
        ("air_temp_c", "temperature_700hpa_c"): (0, 8),
    }
    for (sv, mv), (i, j) in pairs.items():
        ok = [(r[i], r[j]) for r in rows if r[i] is not None and r[j] is not None]
        if not ok:
            out.append(Comparison(station_id, sv, mv, 0, None, None, None, None, None, None))
            continue
        c = Comparison(station_id, sv, mv, len(ok), *_stats([a for a, _ in ok], [b for _, b in ok]))
        if sv == "wind_speed_kmh":
            c.station_hours_over = sum(a >= threshold_kmh for a, _ in ok)
            c.model_hours_over = sum(b >= threshold_kmh for _, b in ok)
            c.both_hours_over = sum(a >= threshold_kmh and b >= threshold_kmh for a, b in ok)
        out.append(c)
    for mv, (k, j) in {"wind_direction_10m_deg": (2, 5), "wind_direction_700hpa_deg": (2, 7), "blend_direction_deg": (2, 11)}.items():
        ok = [(r[k], r[j]) for r in rows if r[k] is not None and r[j] is not None and (r[1] or 0) >= 10]
        diffs = [angular_difference_deg(a, b) for a, b in ok]
        out.append(Comparison(
            station_id, "wind_from_deg", mv, len(ok), None,
            float(np.mean(diffs)) if diffs else None, None, None, None, None,
            note="mae = mean circular difference (deg), station wind >= 10 km/h",
        ))
    return out
