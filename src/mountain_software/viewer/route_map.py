"""Route and summit-grid points coloured by relative exposure, for a map (P5-02).

Colour carries meaning, so it is chosen with care: five steps from light teal
through blue to deep purple, one step per fifth of the M1 rank within the
route and window. The palette avoids green, yellow, orange, red and black, so
it cannot be read as the five-level avalanche danger scale. Points without a
rank are a pale grey-blue. The legend says exactly what the colour is.
"""

from __future__ import annotations

import colorsys
import sqlite3

from .data import _q, exposure_points

LEGEND = "relative exposure to potential wind loading (rank within this route and window)"
# Light teal (lowest fifth of the rank) to deep purple (highest fifth).
PALETTE = ("#cfeae8", "#7ec8d3", "#4a8fc4", "#5a59ad", "#4a1f7a")
NO_RANK = "#c9d1dc"
QUINTILE_LABELS = ("lowest fifth", "second fifth", "middle fifth", "fourth fifth", "highest fifth")


def hex_rgb(colour: str) -> tuple[int, int, int]:
    c = colour.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def danger_scale_like(colour: str) -> str | None:
    """Which danger-scale colour family this colour falls in (green, yellow, orange, red, black), or None."""
    r, g, b = (x / 255 for x in hex_rgb(colour))
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    hue = h * 360
    if v < 0.2:
        return "black"
    if s < 0.15:
        return None  # a grey: no hue to confuse
    if hue < 15 or hue >= 345:
        return "red"
    if hue < 45:
        return "orange"
    if hue < 70:
        return "yellow"
    if hue < 165:
        return "green"
    return None


def quintile(rank: float | None) -> int | None:
    """0 (lowest fifth) to 4 (highest fifth) of a 0..1 rank; None when unranked."""
    if rank is None:
        return None
    return min(4, int(rank * 5))


def colour_for(rank: float | None) -> str:
    q = quintile(rank)
    return NO_RANK if q is None else PALETTE[q]


def map_points(conn: sqlite3.Connection, route_id: str, as_of_utc: str) -> list[dict]:
    """Route points of one stored exposure run, with colour and tooltip fields."""
    age = _q(conn, "SELECT MAX(data_age_hours) AS a FROM exposure_scores WHERE route_id = ? AND as_of_utc = ?",
             (route_id, as_of_utc))
    data_age = age[0]["a"] if age else None
    out = []
    for p in exposure_points(conn, route_id, as_of_utc):
        q = quintile(p["m1"])
        out.append({
            "kind": "route point", "id": f"{route_id} #{p['seq']} (km {p['km']})", "lat": p["lat"], "lon": p["lon"],
            "elev_m": p["elev_m"], "aspect_deg": p["aspect"], "landform": p["landform_class"],
            "m1": None if p["m1"] is None else round(p["m1"], 2), "b0": None if p["b0"] is None else round(p["b0"], 2),
            "data_age_h": None if data_age is None else round(data_age, 1),
            "band": "no rank" if q is None else QUINTILE_LABELS[q], "colour": colour_for(p["m1"]),
        })
    return out


def summit_points(conn: sqlite3.Connection, peak_id: str, as_of_utc: str | None = None) -> list[dict]:
    """A peak's summit-grid points, ranked by the stored summit-grid run for ``as_of_utc`` (P5-04).

    Without a run (or ``as_of_utc``) the points are shown unranked. The rank is within the summit
    grid and window, never compared with a route's rank.
    """
    rows = _q(conn, """SELECT pp.point_id, pp.lat, pp.lon, ROUND(t.dem_elev_m) AS elev_m,
                              ROUND(t.aspect_true_deg) AS aspect, t.landform_class,
                              m.relative_index AS m1, b.relative_index AS b0, m.data_age_hours AS age
                       FROM peak_points pp
                       LEFT JOIN peak_terrain_features t ON t.peak_id = pp.peak_id AND t.point_id = pp.point_id
                       LEFT JOIN peak_exposure_scores m ON m.peak_id = pp.peak_id AND m.point_id = pp.point_id
                            AND m.method = 'M1' AND m.as_of_utc = ?
                       LEFT JOIN peak_exposure_scores b ON b.peak_id = pp.peak_id AND b.point_id = pp.point_id
                            AND b.method = 'B0' AND b.as_of_utc = ?
                       WHERE pp.peak_id = ? ORDER BY pp.point_id""", (as_of_utc, as_of_utc, peak_id))
    out = []
    for r in rows:
        q = quintile(r["m1"])
        out.append({"kind": "summit-grid point", "id": f"{peak_id} #{r['point_id']}", "lat": r["lat"], "lon": r["lon"],
                    "elev_m": r["elev_m"], "aspect_deg": r["aspect"], "landform": r["landform_class"],
                    "m1": None if r["m1"] is None else round(r["m1"], 2), "b0": None if r["b0"] is None else round(r["b0"], 2),
                    "data_age_h": None if r["age"] is None else round(r["age"], 1),
                    "band": ("no rank (no summit-grid run for this time)" if q is None
                             else QUINTILE_LABELS[q] + " (within the summit grid)"),
                    "colour": colour_for(r["m1"])})
    return out


def deck(points: list[dict]):
    """A pydeck map (ships with Streamlit) of the points, with a tooltip."""
    import pydeck as pdk

    data = [{**p, "rgb": list(hex_rgb(p["colour"]))} for p in points]
    lat = sum(p["lat"] for p in points) / len(points)
    lon = sum(p["lon"] for p in points) / len(points)
    layer = pdk.Layer("ScatterplotLayer", data, get_position="[lon, lat]", get_fill_color="rgb", get_radius=45,
                      radius_min_pixels=4, stroked=True, get_line_color=[23, 33, 43], line_width_min_pixels=1,
                      pickable=True)
    tooltip = {"text": "{kind} {id}\nelevation {elev_m} m, aspect {aspect_deg} deg, {landform}\n"
                       "M1 {m1}, B0 {b0} ({band})\ndata age {data_age_h} h"}
    return pdk.Deck(layers=[layer], initial_view_state=pdk.ViewState(latitude=lat, longitude=lon, zoom=12),
                    tooltip=tooltip, map_style=None)
