"""Forecast areas (GeoJSON polygons) and which area each peak falls in.

Point-in-polygon in plain words: from the point, walk due east and count how
many times you cross the area's boundary. An odd count means you started
inside; an even count means outside. A hole (a ring inside the outer ring)
counts too: being inside a hole means being outside the area.

A peak gets the area that contains the most points of its summit grid
(``peak_points``: the summit plus rings out to 1.5 km), not the area of the
summit point alone. Summits often sit on an area boundary: Mount Sir Douglas's
summit point lies about 300 m outside the Kananaskis area, on the BC side of
the Continental Divide, where no forecast is issued. Ties go to the area that
contains the summit, then to the smaller area_id.

Areas and their titles can change between seasons, so a peak's area is
always recomputed from the stored polygons, never hard-coded.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

METHOD_VERSION = "summit-grid-majority-v1"

Ring = list[list[float]]  # [[lon, lat], ...]


def point_in_ring(lon: float, lat: float, ring: Ring) -> bool:
    """Ray casting (even-odd rule) for one closed ring of [lon, lat] points."""
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > lat) != (yj > lat):
            x_cross = xi + (lat - yi) * (xj - xi) / (yj - yi)
            if lon < x_cross:
                inside = not inside
        j = i
    return inside


def point_in_polygon(lon: float, lat: float, polygon: list[Ring]) -> bool:
    """Inside the outer ring and not inside any hole."""
    if not polygon or not point_in_ring(lon, lat, polygon[0]):
        return False
    return not any(point_in_ring(lon, lat, hole) for hole in polygon[1:])


def point_in_geometry(lon: float, lat: float, geometry: dict[str, Any]) -> bool:
    """GeoJSON Polygon or MultiPolygon; anything else is never matched."""
    kind = geometry.get("type")
    coords = geometry.get("coordinates") or []
    if kind == "Polygon":
        return point_in_polygon(lon, lat, coords)
    if kind == "MultiPolygon":
        return any(point_in_polygon(lon, lat, poly) for poly in coords)
    return False


def area_titles(metadata: list[dict]) -> dict[str, str]:
    """area_id -> area name, from the metadata endpoint."""
    out = {}
    for m in metadata or []:
        area = m.get("area") or {}
        if area.get("id") and area.get("name"):
            out[area["id"]] = area["name"]
    return out


def store_areas(
    conn: sqlite3.Connection, areas: dict, titles: dict[str, str], raw_path: str, fetched_utc: str
) -> int:
    """Upsert every area polygon. Returns the number of areas written."""
    features = (areas or {}).get("features") or []
    if not features:
        raise ValueError("areas response has no features")
    rows = []
    for f in features:
        area_id = f.get("id") or (f.get("properties") or {}).get("id")
        geom = f.get("geometry") or {}
        if not area_id or geom.get("type") not in ("Polygon", "MultiPolygon"):
            raise ValueError(f"area feature without id or polygon geometry: {str(f)[:120]}")
        centroid = (f.get("properties") or {}).get("centroid") or [None, None]
        rows.append((
            area_id, titles.get(area_id), centroid[1], centroid[0], json.dumps(f.get("bbox")),
            json.dumps(geom, separators=(",", ":")), raw_path, fetched_utc,
        ))
    with conn:
        conn.executemany(
            """INSERT INTO avcan_areas (area_id, title, centroid_lat, centroid_lon, bbox_json, geometry_json,
                   raw_path, fetched_utc)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(area_id) DO UPDATE SET title = COALESCE(excluded.title, avcan_areas.title),
                   centroid_lat = excluded.centroid_lat, centroid_lon = excluded.centroid_lon,
                   bbox_json = excluded.bbox_json, geometry_json = excluded.geometry_json,
                   raw_path = excluded.raw_path, fetched_utc = excluded.fetched_utc""",
            rows,
        )
    return len(rows)


def area_for_point(conn: sqlite3.Connection, lat: float, lon: float) -> str | None:
    """The stored area that contains the point, or None. First match by area_id if areas overlap."""
    for area_id, bbox_json, geom_json in conn.execute(
        "SELECT area_id, bbox_json, geometry_json FROM avcan_areas ORDER BY area_id"
    ):
        bbox = json.loads(bbox_json) if bbox_json else None
        if bbox and not (bbox[0] <= lon <= bbox[2] and bbox[1] <= lat <= bbox[3]):
            continue
        if point_in_geometry(lon, lat, json.loads(geom_json)):
            return area_id
    return None


def majority_area(points: list[tuple[float, float]], area_of) -> tuple[str | None, int]:
    """Area holding the most points, and how many. ``points[0]`` is the summit; it breaks ties.

    ``area_of(lat, lon)`` returns an area_id or None. Pure apart from that function.
    """
    counts: dict[str, int] = {}
    summit_area = None
    for i, (lat, lon) in enumerate(points):
        a = area_of(lat, lon)
        if i == 0:
            summit_area = a
        if a is not None:
            counts[a] = counts.get(a, 0) + 1
    if not counts:
        return None, 0
    best = max(counts.values())
    tied = sorted(a for a, n in counts.items() if n == best)
    winner = summit_area if summit_area in tied else tied[0]
    return winner, best


def map_peaks(conn: sqlite3.Connection, mapped_utc: str) -> dict[str, str | None]:
    """Give every peak with a summit grid its forecast area. Returns peak_id -> area_id (None: no grid point in any area)."""
    out: dict[str, str | None] = {}
    peak_ids = [r[0] for r in conn.execute("SELECT DISTINCT peak_id FROM peak_points ORDER BY peak_id")]
    with conn:
        for peak_id in peak_ids:
            pts = [(r[0], r[1]) for r in conn.execute(
                "SELECT lat, lon FROM peak_points WHERE peak_id = ? ORDER BY point_id", (peak_id,)
            )]
            area_id, inside = majority_area(pts, lambda la, lo: area_for_point(conn, la, lo))
            out[peak_id] = area_id
            if area_id is None:
                conn.execute("DELETE FROM peak_forecast_areas WHERE peak_id = ?", (peak_id,))
                continue
            summit_inside = int(area_for_point(conn, *pts[0]) == area_id)
            conn.execute(
                """INSERT INTO peak_forecast_areas (peak_id, area_id, points_inside, points_total, summit_inside,
                       method_version, mapped_utc) VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(peak_id) DO UPDATE SET area_id = excluded.area_id,
                       points_inside = excluded.points_inside, points_total = excluded.points_total,
                       summit_inside = excluded.summit_inside, method_version = excluded.method_version,
                       mapped_utc = excluded.mapped_utc""",
                (peak_id, area_id, inside, len(pts), summit_inside, METHOD_VERSION, mapped_utc),
            )
    return out
