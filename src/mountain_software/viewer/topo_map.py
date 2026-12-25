"""The topo map page (P6-08): one self-contained HTML page per peak.

``build`` collects everything the page draws; ``render`` puts it into
``topo_map.html``. The Streamlit page embeds the result and ``mountain topo
export`` writes it to a file, so both show the same map.

What comes from where:

* scores, slope, aspect, contours and click readings: our MRDEM-30 window;
* the topographic base sheet: NRCan Toporama, drawn by their map server;
* the 3D shape and shading: open Terrain Tiles on AWS (display only, no score uses it).

The page asks those two servers for the tiles in view, and a CDN for the map
library (pinned and checksummed). Nothing from the database is sent anywhere.
"""

from __future__ import annotations

import base64
import json
import math
import sqlite3
import zlib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from ..exposure import index as ex
from ..exposure import surface as sf
from ..geo import haversine_m
from ..terrain.features import LANDFORM_CLASSES
from .data import _q
from .route_map import PALETTE, QUINTILE_LABELS

TEMPLATE = Path(__file__).with_name("topo_map.html")
AVCAN = "https://avalanche.ca/forecasts"
LABEL = "relative exposure to potential wind loading"
CONTOUR_M, INDEX_CONTOUR_M = 100, 500
NEARBY_KM = 15.0
MAX_REPORTS = 200
NONE = 255  # "no value" in the 8-bit grids
NONE16 = 65535
CALM = 254  # scored, but the wind never passed the transport threshold there
ASPECTS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
ENOUGH_CELLS = 50  # as in topo_map.html: fewer cells of one kind of slope say nothing
FMT = "%Y-%m-%dT%H:%M:%SZ"

# Eight aspect sectors (N first, clockwise). Cool hues only: nothing like the danger scale.
ASPECT_COLOURS = ("#2f5fa8", "#5f5fc4", "#9a62c6", "#cf8fd4", "#e9dff0", "#b9dfe6", "#6fc0cf", "#3f8fc0")
# Slope steps in degrees: one blue-grey ramp, light = flat.
SLOPE_STEPS = (0, 15, 25, 30, 35, 40, 45, 55)
SLOPE_COLOURS = ("#eef2f6", "#d5dee8", "#b7c6d6", "#96abc2", "#748fae", "#557397", "#3a587d", "#223c5e")
# Where the two methods agree and differ: both, M1 only, B0 only.
COMPARE_COLOURS = ("#4a1f7a", "#c46fd0", "#4fb3c6")


def _mercator(lon: np.ndarray, lat: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Web Mercator in 0..1, as the map library uses."""
    return (np.asarray(lon) + 180) / 360, 0.5 - np.log(np.tan(np.pi / 4 + np.radians(lat) / 2)) / (2 * np.pi)


def _lonlat(grid, rows, cols) -> tuple[np.ndarray, np.ndarray]:
    """Longitude and latitude of fractional cell-centre positions."""
    from rasterio.warp import transform

    a, _, c, _, e, f = grid.transform
    lon, lat = transform(grid.crs, "EPSG:4326", list(c + (np.ravel(cols) + 0.5) * a), list(f + (np.ravel(rows) + 0.5) * e))
    return np.array(lon), np.array(lat)


def placement(grid) -> dict:
    """The window's four corners, and the map-to-cell fit a click uses (cells, from an offset origin)."""
    h, w = grid.z.shape
    lon, lat = _lonlat(grid, [-0.5, -0.5, h - 0.5, h - 0.5], [-0.5, w - 0.5, w - 0.5, -0.5])
    rr, cc = np.meshgrid(np.linspace(0, h - 1, 9), np.linspace(0, w - 1, 9), indexing="ij")
    glon, glat = _lonlat(grid, rr, cc)
    x, y = _mercator(glon, glat)
    x0, y0 = float(x.mean()), float(y.mean())
    m = np.column_stack([x - x0, y - y0, np.ones(x.size)])
    fit = np.linalg.lstsq(m, np.column_stack([rr.ravel(), cc.ravel()]), rcond=None)[0]
    return {"corners": [[round(float(a), 7), round(float(b), 7)] for a, b in zip(lon, lat)],
            "origin": [x0, y0], "row": fit[:, 0].tolist(), "col": fit[:, 1].tolist()}


def contours(grid, step_m: int = CONTOUR_M) -> dict:
    """Contour lines of the DEM window as GeoJSON."""
    import contourpy  # installed with matplotlib

    z = np.ma.masked_invalid(grid.z)
    gen = contourpy.contour_generator(z=z)
    feats = []
    for level in range(math.ceil(float(z.min()) / step_m) * step_m, int(z.max()) + 1, step_m):
        parts = []
        for line in gen.lines(level):
            if len(line) < 8:
                continue
            lon, lat = _lonlat(grid, line[:, 1], line[:, 0])
            parts.append([[round(float(a), 5), round(float(b), 5)] for a, b in zip(lon, lat)])
        if parts:
            feats.append({"type": "Feature", "properties": {"m": level, "index": level % INDEX_CONTOUR_M == 0},
                          "geometry": {"type": "MultiLineString", "coordinates": parts}})
    return {"type": "FeatureCollection", "features": feats}


def reports_near(conn: sqlite3.Connection, lat: float, lon: float, as_of: datetime, km: float = NEARBY_KM) -> list[dict]:
    """Reports within ``km`` that existed at ``as_of``, newest first: title, link, date, wind labels.

    Both the observation and the publication must lie before ``as_of``. Trip reports carry a date
    without a time, so they count from the next day on. A rejected label is not shown; an accepted
    one shows the reviewer's value and replaces the open proposals of that report.
    """
    now, today = as_of.astimezone(UTC).strftime(FMT), as_of.astimezone(UTC).strftime("%Y-%m-%d")
    dlat, dlon = km / 111.0, km / (111.0 * math.cos(math.radians(lat)))
    box = (lat - dlat, lat + dlat, lon - dlon, lon + dlon)
    rows = _q(conn, """SELECT 'MIN report' AS kind, m.title, m.url, m.observed_utc AS date, m.lat, m.lon,
                              (SELECT GROUP_CONCAT(DISTINCT COALESCE(l.final_wind_effect, l.proposed_wind_effect))
                               FROM label_candidates l
                               WHERE l.submission_id = m.submission_id AND l.review_status = 'accepted') AS reviewed,
                              (SELECT GROUP_CONCAT(DISTINCT l.proposed_wind_effect) FROM label_candidates l
                               WHERE l.submission_id = m.submission_id AND l.review_status = 'todo') AS wind
                       FROM min_submissions m WHERE m.lat BETWEEN ? AND ? AND m.lon BETWEEN ? AND ?
                         AND m.observed_utc <= ? AND COALESCE(m.published_utc, m.observed_utc) <= ?""", (*box, now, now))
    rows += _q(conn, """SELECT 'Trip report' AS kind, r.title, r.url, COALESCE(r.observed_date, r.published_date) AS date,
                               r.lat, r.lon, NULL AS reviewed, (SELECT GROUP_CONCAT(DISTINCT f.label) FROM web_facts f WHERE f.url = r.url) AS wind
                        FROM web_reports r WHERE r.lat BETWEEN ? AND ? AND r.lon BETWEEN ? AND ?
                          AND COALESCE(r.observed_date, r.published_date) < ? AND COALESCE(r.published_date, r.observed_date) < ?""",
               (*box, today, today))
    out = []
    for r in rows:
        if haversine_m(lat, lon, r["lat"], r["lon"]) > km * 1000:
            continue
        url = r["url"] if str(r["url"]).startswith(("https://", "http://")) else None
        out.append({"kind": r["kind"], "title": r["title"] or "Untitled", "url": url, "date": r["date"][:10],
                    "lat": r["lat"], "lon": r["lon"], "reviewed": bool(r["reviewed"]),
                    "wind": (r["reviewed"] or r["wind"] or "").replace(",", ", ").replace("_", " ")})
    return sorted(out, key=lambda r: r["date"], reverse=True)[:MAX_REPORTS]


def _bytes01(values: np.ndarray) -> np.ndarray:
    """0..1 into 0..250, missing into 255. Rounded down, so no value crosses into the next fifth."""
    return np.where(np.isfinite(values), np.floor(np.nan_to_num(values) * 250 + 1e-9), NONE).astype("uint8")


def _hundredths(degrees: np.ndarray) -> np.ndarray:
    """Degrees in hundredths, missing into 65535: fine enough that classes come out as from the full value."""
    return np.where(np.isfinite(degrees), np.round(np.nan_to_num(degrees) * 100), NONE16).astype("<u2")


def windows(as_of: datetime) -> list[tuple[str, datetime, datetime]]:
    return [("Last 72 h", as_of - timedelta(hours=72), as_of),
            ("Next 24 h", as_of, as_of + timedelta(hours=24)),
            ("24 to 48 h", as_of + timedelta(hours=24), as_of + timedelta(hours=48))]


def top_aspect(aspect_true: np.ndarray, m1_rank: np.ndarray) -> dict | None:
    """The aspect with the largest share of its ground in the highest fifth of M1, and that share."""
    ok = np.isfinite(aspect_true) & np.isfinite(m1_rank)
    if not ok.any():
        return None
    sector = np.round(aspect_true[ok] / 45).astype(int) % 8
    n = np.bincount(sector, minlength=8)
    # The same fifths as on the map: 0..250, rounded down.
    top = np.bincount(sector, weights=_bytes01(m1_rank[ok]) >= 200, minlength=8)
    share = np.where(n >= ENOUGH_CELLS, top / np.maximum(n, 1), -1.0)
    best = int(share.argmax())
    return {"name": ASPECTS[best], "share": round(float(share[best]), 3)} if share[best] > 0 else None


def _window_info(name: str, w: sf.SurfaceWindow, scored: np.ndarray, aspect_true: np.ndarray) -> dict:
    return {"name": name, "forecast": w.is_forecast, "start": w.start.strftime(FMT), "end": w.end.strftime(FMT),
            "hours": w.hours, "hours_used": w.hours_used, "transport_hours": w.transport_hours, "near_ground_hours": w.near_ground_hours,
            "max_wind_kmh": None if w.max_wind_kmh is None else round(w.max_wind_kmh),
            "snowfall_cm": None if w.snowfall_cm is None else round(w.snowfall_cm, 1),
            "data_age_h": None if w.data_age_hours is None else round(w.data_age_hours, 1),
            "no_weather": bool((scored & ~np.isfinite(w.m1_net)).any()),
            "calm_share": round(float((np.isfinite(w.m1_net) & ~w.moved).sum() / max(1, np.isfinite(w.m1_net).sum())), 2),
            "stitched_share": round(w.stitched_fraction, 3), "all_calm": not bool(w.moved.any()),
            "aspect": top_aspect(aspect_true, w.m1_rank),
            "ranked": bool(np.isfinite(w.m1_rank).any())}


def build(conn: sqlite3.Connection, peak_id: str, as_of: datetime, params: ex.ExposureParams | None = None) -> dict:
    """Everything the page needs for one peak and time. Raises ValueError with the fix when data is missing."""
    p = params or ex.ExposureParams()
    t = sf.peak_terrain_surface(conn, peak_id, p)
    grid = t.grid
    code = {name: i for i, name in enumerate(LANDFORM_CLASSES)}
    layers: list[tuple[str, np.ndarray]] = [
        ("elev", np.where(np.isfinite(grid.z), np.round(np.nan_to_num(grid.z)), -9999).astype("<i2")),
        ("slope", _hundredths(t.slope)),
        ("aspect", _hundredths(t.aspect_true)),
        ("landform", np.vectorize(lambda n: code.get(n, NONE), otypes=["uint8"])(t.landform)),
        # Half degrees, held within +-63.5; -128 = no value.
        ("sx", np.where(np.isfinite(t.sx), np.clip(np.round(np.nan_to_num(t.sx) * 2), -127, 127), -128).astype("int8")),
    ]
    info = []
    for i, (name, start, end) in enumerate(windows(as_of)):
        w = sf.score_window(conn, t, start, end, as_of, p)
        info.append(_window_info(name, w, t.scored, t.aspect_true))
        m1 = np.where(np.isfinite(w.m1_net) & ~w.moved, CALM, _bytes01(w.m1_rank)).astype("uint8")
        layers += [(f"m1_{i}", m1), (f"b0_{i}", _bytes01(w.b0))]
    blob, index, at = b"", {}, 0
    for name, arr in layers:
        raw = arr.tobytes()
        raw += b"\0" * (-len(raw) % 4)
        index[name] = {"at": at, "n": int(arr.size), "type": {"<i2": "i2", "<u2": "u2", "|u1": "u1", "|i1": "i1"}[arr.dtype.str]}
        blob += raw
        at += len(raw)
    peak = _q(conn, "SELECT name, published_elev_m FROM peaks WHERE peak_id = ?", (peak_id,))[0]
    others = _q(conn, "SELECT name, summit_lat AS lat, summit_lon AS lon FROM peaks WHERE peak_id <> ? AND summit_lat IS NOT NULL", (peak_id,))
    return {
        "peak": {"id": peak_id, "name": peak["name"], "lat": t.summit_lat, "lon": t.summit_lon, "elev_m": peak["published_elev_m"]},
        "others": [o for o in others if haversine_m(t.summit_lat, t.summit_lon, o["lat"], o["lon"]) < 40_000],
        "as_of": as_of.astimezone(UTC).strftime(FMT), "shape": list(grid.z.shape), "res_m": grid.res_m,
        "place": placement(grid), "layers": index, "directions": len(t.directions), "windows": info,
        "landforms": [n.replace("_", " ") for n in LANDFORM_CLASSES], "threshold_kmh": p.transport_threshold_kmh,
        "b0_half_window_deg": p.b0_half_window_deg, "contours": contours(grid),
        "reports": reports_near(conn, t.summit_lat, t.summit_lon, as_of), "nearby_km": NEARBY_KM,
        "style": {"rank": PALETTE, "rank_names": QUINTILE_LABELS, "aspect": ASPECT_COLOURS, "slope": SLOPE_COLOURS,
                  "slope_steps": SLOPE_STEPS, "compare": COMPARE_COLOURS},
        "label": LABEL, "avcan": AVCAN, "method": sf.METHOD_VERSION,
        "blob": base64.b64encode(zlib.compress(blob, 6)).decode("ascii"),
    }


def render(payload: dict, home: str | None = None) -> str:
    """The page as one HTML string. ``home`` is the link of its "All peaks" button, if it is part of a site."""
    payload = {**payload, "home": home}
    # "<" never appears raw inside the data, so no stored title can close the script element.
    data = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).replace("<", "\\u003c")
    return TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", data)
