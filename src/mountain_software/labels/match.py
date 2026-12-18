"""Link a MIN report to the nearest route point or summit-grid point (P3-02).

A report within ``MAX_MATCH_M`` (2 km) of a point we score is matched to that
point; anything farther is kept as region-level context only, because a
report from the next valley says little about one ridge.
"""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass

from ..geo import haversine_m

MAX_MATCH_M = 2000.0


@dataclass(frozen=True)
class Match:
    kind: str  # 'route', 'peak' or 'region'
    target_id: str | None  # route_id or peak_id
    point: int | None  # route seq or peak point_id
    distance_m: float | None
    peak_id: str | None  # the peak this point belongs to, when known


def _points(conn: sqlite3.Connection, lat: float, lon: float, pad_m: float):
    dlat = pad_m / 111_195
    dlon = pad_m / (111_195 * max(math.cos(math.radians(lat)), 0.1))
    box = (lat - dlat, lat + dlat, lon - dlon, lon + dlon)
    yield from (
        ("route", r[0], r[1], r[2], r[3], r[4])
        for r in conn.execute(
            """SELECT p.route_id, p.seq, p.lat, p.lon, r.peak_id FROM route_points p JOIN routes r USING (route_id)
               WHERE p.lat BETWEEN ? AND ? AND p.lon BETWEEN ? AND ?""",
            box,
        )
    )
    yield from (
        ("peak", r[0], r[1], r[2], r[3], r[0])
        for r in conn.execute(
            "SELECT peak_id, point_id, lat, lon FROM peak_points WHERE lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?", box
        )
    )


def nearest(conn: sqlite3.Connection, lat: float, lon: float, max_m: float = MAX_MATCH_M) -> Match:
    """Nearest route or summit-grid point within ``max_m``; ties go to the route point (it is a travelled line)."""
    best = None
    for kind, target, point, plat, plon, peak in _points(conn, lat, lon, max_m):
        d = haversine_m(lat, lon, plat, plon)
        key = (d, 0 if kind == "route" else 1, target, point)
        if d <= max_m and (best is None or key < best[0]):
            best = (key, Match(kind, target, point, round(d, 1), peak))
    return best[1] if best else Match("region", None, None, None, None)
