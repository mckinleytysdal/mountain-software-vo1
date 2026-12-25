"""One page with the wind over the whole range from the stored HRDPS grids (P6-14)."""

from __future__ import annotations

import base64
import json
import sqlite3
from pathlib import Path

import numpy as np

from ..weather import hrdps_grid as hg
from .route_map import PALETTE

TEMPLATE = Path(__file__).with_name("range_page.html")
HEIGHTS_M = (2500, 3000, 3500)
STEP_H = 3
FASTEST_KMH = 254


def _b64(a: np.ndarray) -> str:
    return base64.b64encode(np.ascontiguousarray(a).tobytes()).decode("ascii")


def north_turn_deg(crs, transform, shape) -> float:
    """How far true north is turned clockwise from straight up, in the middle of the window."""
    from rasterio.warp import transform as project

    x, y = transform @ (shape[1] / 2, shape[0] / 2)
    (lon,), (lat,) = project(crs, "EPSG:4326", [x], [y])
    (x2,), (y2,) = project("EPSG:4326", crs, [lon], [lat + 0.1])
    return float(np.degrees(np.arctan2(x2 - x, y2 - y)))


def build(conn: sqlite3.Connection, out: Path) -> Path | None:
    """Write ``out/range.html`` from the newest stored run, or nothing when no run is stored yet."""
    rows = [r for r in hg.newest_hours(conn) if r["lead_hour"] % STEP_H == 0]
    if not rows:
        return None
    hours, crs, tr, shape = [], None, None, None
    for r in rows:
        fields, crs, tr = hg.read_hour(r["raw_path"])
        layers = []
        for h in HEIGHTS_M:
            speed, frm = hg.wind_at_height(fields, float(h))
            shape = speed.shape
            ground = ~np.isfinite(speed)
            layers.append({
                "s": _b64(np.where(ground, 255, np.clip(np.round(np.nan_to_num(speed) * 3.6), 0, FASTEST_KMH)).astype("uint8")),
                "d": _b64(np.round(np.nan_to_num(frm) / 2).astype("uint8")),  # steps of 2 degrees
            })
        hours.append({"valid": r["valid_time_utc"], "lead": r["lead_hour"], "layers": layers})
    peaks = conn.execute("SELECT peak_id, name, summit_lat, summit_lon FROM peaks WHERE summit_lat IS NOT NULL").fetchall()
    rr, cc = hg.cell_index(crs, tr, shape, [p[3] for p in peaks], [p[2] for p in peaks])
    data = {
        "issue": rows[0]["issue_time_utc"], "rows": shape[0], "cols": shape[1], "heights": HEIGHTS_M, "hours": hours,
        "north": north_turn_deg(crs, tr, shape), "palette": PALETTE, "method": hg.METHOD_VERSION,
        "peaks": [{"id": p[0], "name": p[1], "r": int(a), "c": int(b)} for p, a, b in zip(peaks, rr, cc) if a >= 0],
    }
    text = json.dumps(data, separators=(",", ":"), ensure_ascii=True).replace("<", "\\u003c")
    out.mkdir(parents=True, exist_ok=True)
    path = out / "range.html"
    path.write_text(TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", text), encoding="utf-8")
    return path
