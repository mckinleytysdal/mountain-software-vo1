"""Summit-point peaks: a grid of sample points around a summit.

Analogy: without a GPS track of a climb, you can still study a peak by
dropping pins around its top, like spokes on a wheel. The summit is the hub
(ring 0); every 250 m outwards there is a ring of 8 pins, one per compass
direction (N, NE, E, ..., NW). The pins then get weather cells and terrain
exactly as route points do.

The grid is stored in ``peak_points``. Reloading a peak whose grid has not
changed does nothing, because replacing the grid would delete (through the
foreign keys) every weather-cell link and terrain row built on it.
"""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass
from typing import Any

from ..geo import EARTH_RADIUS_M

METHOD_VERSION = "summit-grid-v1"
DEFAULT_RADIUS_M = 1500.0
RING_SPACING_M = 250.0
BEARINGS_DEG = (0.0, 45.0, 90.0, 135.0, 180.0, 225.0, 270.0, 315.0)


@dataclass(frozen=True)
class PeakPoint:
    point_id: int
    ring: int
    ring_m: float
    bearing_deg: float | None
    lat: float
    lon: float


def destination(lat: float, lon: float, bearing_deg: float, distance_m: float) -> tuple[float, float]:
    """Point reached from (lat, lon) after ``distance_m`` on an initial bearing (sphere)."""
    d = distance_m / EARTH_RADIUS_M
    b = math.radians(bearing_deg)
    p1, l1 = math.radians(lat), math.radians(lon)
    p2 = math.asin(math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(b))
    l2 = l1 + math.atan2(math.sin(b) * math.sin(d) * math.cos(p1), math.cos(d) - math.sin(p1) * math.sin(p2))
    return math.degrees(p2), (math.degrees(l2) + 540.0) % 360.0 - 180.0


def summit_grid(
    lat: float,
    lon: float,
    radius_m: float = DEFAULT_RADIUS_M,
    spacing_m: float = RING_SPACING_M,
    bearings_deg: tuple[float, ...] = BEARINGS_DEG,
) -> list[PeakPoint]:
    """Summit plus rings every ``spacing_m`` out to ``radius_m`` (inclusive), one point per bearing.

    Pure function. With the defaults: 1 + 6 rings x 8 bearings = 49 points.
    """
    if radius_m < 0 or spacing_m <= 0:
        raise ValueError("radius must be >= 0 and spacing > 0")
    points = [PeakPoint(0, 0, 0.0, None, round(lat, 6), round(lon, 6))]
    n_rings = int(math.floor(radius_m / spacing_m + 1e-9))
    for ring in range(1, n_rings + 1):
        dist = ring * spacing_m
        for b in bearings_deg:
            la, lo = destination(lat, lon, b, dist)
            points.append(PeakPoint(len(points), ring, dist, b, round(la, 6), round(lo, 6)))
    return points


def check_peaks(manifest: dict[str, Any]) -> None:
    """Raise ValueError for a peak with half a summit point, an impossible one, or a bad radius."""
    regions = {r["region_id"] for r in manifest.get("regions", [])}
    ids = [p["peak_id"] for p in manifest.get("peaks", [])]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate peak_id in manifest")
    for p in manifest.get("peaks", []):
        pid = p["peak_id"]
        if p["region_id"] not in regions:
            raise ValueError(f"peak {pid} names unknown region {p['region_id']}")
        has_lat, has_lon = "summit_lat" in p, "summit_lon" in p
        if has_lat != has_lon:
            raise ValueError(f"peak {pid}: give both summit_lat and summit_lon, or neither")
        if has_lat:
            if not (-90 <= float(p["summit_lat"]) <= 90 and -180 <= float(p["summit_lon"]) <= 180):
                raise ValueError(f"peak {pid}: summit point out of range")
            if not str(p.get("summit_source", "")).strip():
                raise ValueError(f"peak {pid}: summit_source is required with a summit point")
        if "sample_radius_m" in p and float(p["sample_radius_m"]) <= 0:
            raise ValueError(f"peak {pid}: sample_radius_m must be positive")


def store_peak_points(conn: sqlite3.Connection, peak_id: str, points: list[PeakPoint]) -> bool:
    """Write the grid for one peak. Returns False (and writes nothing) when it is unchanged."""
    stored = conn.execute(
        "SELECT point_id, ring, ring_m, bearing_deg, lat, lon, method_version FROM peak_points WHERE peak_id = ? ORDER BY point_id",
        (peak_id,),
    ).fetchall()
    new = [(p.point_id, p.ring, p.ring_m, p.bearing_deg, p.lat, p.lon, METHOD_VERSION) for p in points]
    if [tuple(r) for r in stored] == new:
        return False
    with conn:
        conn.execute("DELETE FROM peak_points WHERE peak_id = ?", (peak_id,))
        conn.executemany(
            """INSERT INTO peak_points (peak_id, point_id, ring, ring_m, bearing_deg, lat, lon, method_version)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            [(peak_id, *row) for row in new],
        )
    return True


def load_peak_points(conn: sqlite3.Connection, manifest: dict[str, Any]) -> dict[str, int | None]:
    """Build the grid for every manifest peak with a summit point.

    Returns peak_id -> number of points written, or None when the stored grid
    was already the same. Peaks without a summit point are left alone.
    """
    out: dict[str, int | None] = {}
    for p in manifest.get("peaks", []):
        if "summit_lat" not in p:
            continue
        radius = float(p.get("sample_radius_m", DEFAULT_RADIUS_M))
        points = summit_grid(float(p["summit_lat"]), float(p["summit_lon"]), radius)
        out[p["peak_id"]] = len(points) if store_peak_points(conn, p["peak_id"], points) else None
    return out
