"""The 11,000ers catalogue (P5-05, D77).

Builds ``data/peaks/11000ers.toml`` from McKinley's own list of the 58 Canadian Rockies peaks
over 11,000 ft, with summit points from the Canadian Geographical Names Database (CGNDB,
Open Government Licence - Canada) checked against the MRDEM-30 elevation model:

- A CGNDB name point is where the name is placed, not a surveyed summit. Each point is moved
  to the highest DEM cell within ``SNAP_M`` (300 m); when higher ground lies within
  ``SEARCH_M`` (1 km) but farther than ``SNAP_M``, the point is kept and the peak is flagged
  for review instead of guessing which summit was meant.
- Sub-peaks that share their massif's name point (Mount Bryce Centre Peak, Mount Goodsir
  Centre Peak and North Tower) and names with no CGNDB entry get no summit point: they are
  listed, flagged ``needs_summit_point``, and not scored.
- Each peak gets the region of its nearest anchor peak (``REGION_ANCHORS``); regions are
  groups for weather backfill and region holdout, not forecast areas.

The pure functions are tested offline; ``scripts/build_11000ers.py`` does the fetching.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

import numpy as np

METHOD_VERSION = "elevenk-catalogue-v1"
FEET_11000_M = 3352.8
SNAP_M = 300.0
SEARCH_M = 1000.0
# Generous box around the Canadian Rockies 11,000ers (Harrison in the south, Robson in the north).
BOX = {"south": 49.8, "north": 53.4, "west": -119.6, "east": -114.8}
SUMMIT_CONCISE = {"MTN", "PEAK", "MT"}

# Names on McKinley's list -> the CGNDB name to look up.
LYELL = re.compile(r"^(?P<name>.+?) \((?P<alias>Lyell [IV]+)\)$")
SUB_PEAK = re.compile(r"^(?P<parent>.+?) — (?P<part>.+)$")
SIDE = re.compile(r"^(?P<parent>.+?) \((?P<side>North|South)\)$")
# Sub-peaks that are the massif's high point and so may use its name point.
MAIN_PARTS = {"Main Summit", "South Tower"}

# region_id -> (name, anchor peak name on the list). The three existing regions keep their ids.
REGION_ANCHORS: dict[str, tuple[str, str]] = {
    "robson": ("Mount Robson group", "Mount Robson"),
    "clemenceau": ("Clemenceau Icefield group", "Mount Clemenceau"),
    "jasper": ("Jasper: Edith Cavell and Fryatt", "Mount Edith Cavell"),
    "brazeau": ("Brazeau and Maligne", "Mount Brazeau"),
    "icefield": ("Columbia Icefield (Athabasca)", "Mount Athabasca"),
    "lyell_forbes": ("Lyells, Forbes and Mons area", "Mount Forbes"),
    "clearwater": ("Clearwater and Siffleur", "Recondite Peak"),
    "lake_louise": ("Lake Louise (North Victoria group)", "Mount Victoria (South)"),
    "goodsir": ("Goodsirs (Yoho and Kootenay)", "Mount Goodsir — South Tower"),
    "assiniboine": ("Mount Assiniboine group", "Mount Assiniboine"),
    "burstall": ("Burstall (Mount Sir Douglas and the French-Haig-Robertson line)", "Mount Sir Douglas"),
    "joffre": ("Mount Joffre group", "Mount Joffre"),
    "elk": ("Elk Range (Mount Harrison)", "Mount Harrison"),
}


def peak_id(name: str) -> str:
    """'Mount Victoria (North)' -> 'victoria_north'; 'Edward Peak (Lyell II)' -> 'edward_peak_lyell_ii'."""
    s = re.sub(r"^Mount ", "", name.replace("—", " "))
    s = re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")
    return s


def cgndb_name(name: str) -> tuple[str, str | None]:
    """(name to look up, the part when this is a sub-peak of a named massif, else None)."""
    if m := LYELL.match(name):
        return m["name"], None
    if m := SIDE.match(name):
        return m["parent"], "Main Summit" if m["side"] == "South" else m["side"]
    if m := SUB_PEAK.match(name):
        return m["parent"], m["part"]
    return name, None


def in_box(lat: float, lon: float) -> bool:
    return BOX["south"] <= lat <= BOX["north"] and BOX["west"] <= lon <= BOX["east"]


def pick_point(items: Iterable[dict], name: str) -> dict | None:
    """The CGNDB record for a summit named exactly ``name`` inside the Rockies box.

    Alberta and BC often list the same border peak twice at the same point; those are one
    point. Returns None when there is no match, and raises when two different points match
    (a real ambiguity a person must settle).
    """
    hits = [i for i in items if i["name"].lower() == name.lower() and i["concise"]["code"] in SUMMIT_CONCISE
            and in_box(i["latitude"], i["longitude"])]
    points = {(round(i["latitude"], 5), round(i["longitude"], 5)) for i in hits}
    if not hits:
        return None
    if len(points) > 1:
        raise ValueError(f"{name}: {len(points)} different CGNDB summit points")
    return sorted(hits, key=lambda i: i["id"])[0]


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6_371_008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


@dataclass
class HighPoint:
    drow: int
    dcol: int
    elev_m: float
    dist_m: float


def high_point(z: np.ndarray, res_m: float, row: float, col: float, radius_m: float) -> HighPoint | None:
    """Highest cell within ``radius_m`` of the fractional cell (row, col). Ties: the nearest."""
    r0, c0 = int(round(row)), int(round(col))
    k = int(math.ceil(radius_m / res_m))
    best = None
    for dr in range(-k, k + 1):
        for dc in range(-k, k + 1):
            rr, cc = r0 + dr, c0 + dc
            if not (0 <= rr < z.shape[0] and 0 <= cc < z.shape[1]):
                continue
            d = math.hypot(rr - row, cc - col) * res_m
            v = z[rr, cc]
            if d > radius_m or not np.isfinite(v):
                continue
            if best is None or v > best.elev_m or (v == best.elev_m and d < best.dist_m):
                best = HighPoint(rr - r0, cc - c0, float(v), d)
    return best


def nearest_region(lat: float, lon: float, anchors: dict[str, tuple[float, float]]) -> str:
    return min(anchors, key=lambda r: distance_m(lat, lon, *anchors[r]))


@dataclass
class PeakRow:
    name: str
    peak_id: str
    order: int
    cgndb_id: str | None = None
    cgndb_lat: float | None = None
    cgndb_lon: float | None = None
    summit_lat: float | None = None
    summit_lon: float | None = None
    dem_elev_m: float | None = None
    snap_m: float | None = None
    region_id: str | None = None
    needs_summit_point: bool = False
    flags: list[str] = field(default_factory=list)
    note: str = ""


# (lat, lon) -> (summit lat, summit lon, DEM elevation, snap distance, higher ground within SEARCH_M farther than SNAP_M)
DemCheck = Callable[[float, float], tuple[float, float, float, float, bool] | None]


def build(names: list[str], lookup: Callable[[str], list[dict]], dem_check: DemCheck | None) -> list[PeakRow]:
    """One row per name on the list, in list order. ``lookup`` returns CGNDB items for a name."""
    rows: list[PeakRow] = []
    for i, name in enumerate(names, start=1):
        row = PeakRow(name=name, peak_id=peak_id(name), order=i)
        query, part = cgndb_name(name)
        if part is not None and part not in MAIN_PARTS:
            row.needs_summit_point = True
            row.note = f"sub-peak of {query}; CGNDB has one name point for the massif"
            rows.append(row)
            continue
        rec = pick_point(lookup(query), query)
        if rec is None:
            row.needs_summit_point = True
            row.note = f"no CGNDB summit named '{query}' in the Rockies box"
            rows.append(row)
            continue
        row.cgndb_id, row.cgndb_lat, row.cgndb_lon = rec["id"], rec["latitude"], rec["longitude"]
        row.summit_lat, row.summit_lon = row.cgndb_lat, row.cgndb_lon
        if part is not None:
            row.note = f"main summit of {query}, placed at its CGNDB name point"
        if dem_check is not None:
            got = dem_check(row.cgndb_lat, row.cgndb_lon)
            if got is None:
                row.flags.append("outside DEM")
            else:
                lat, lon, elev, snap, higher_nearby = got
                row.summit_lat, row.summit_lon, row.dem_elev_m, row.snap_m = lat, lon, elev, snap
                if higher_nearby:
                    row.flags.append(f"higher ground within {SEARCH_M:.0f} m but over {SNAP_M:.0f} m from the name point")
                if elev < FEET_11000_M - 150:
                    row.flags.append(f"DEM high point {elev:.0f} m, well under 11,000 ft")
        rows.append(row)
    anchors = {}
    for rid, (_, anchor) in REGION_ANCHORS.items():
        a = next((r for r in rows if r.name == anchor), None)
        if a is not None and a.summit_lat is not None:
            anchors[rid] = (a.summit_lat, a.summit_lon)
    for r in rows:
        if r.summit_lat is not None and anchors:
            r.region_id = nearest_region(r.summit_lat, r.summit_lon, anchors)
        else:
            parent = cgndb_name(r.name)[0]
            sib = next((s for s in rows if s.summit_lat is not None and cgndb_name(s.name)[0] == parent), None)
            r.region_id = sib.region_id if sib else None
    return rows


def unplaced(manifest_path=None) -> list[dict]:
    """Listed peaks that are not loaded because they have no summit point yet (for status pages)."""
    from ..routes import DEFAULT_MANIFEST, load_manifest

    try:
        m = load_manifest(manifest_path or DEFAULT_MANIFEST)
    except (OSError, ValueError):
        return []
    return [{"peak_id": p["peak_id"], "name": p["name"], "why": p.get("notes", "")} for p in m.get("unplaced_peaks", [])]


def _toml_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def to_toml(rows: list[PeakRow], source_note: str, retrieved: str, regions_used: set[str] | None = None) -> str:
    """The catalogue file: header, the regions it uses, then one [[peaks]] block per row."""
    used = regions_used if regions_used is not None else {r.region_id for r in rows if r.region_id}
    out = [
        "# The Canadian Rockies 11,000ers (P5-05, decision D77). Generated by scripts/build_11000ers.py;",
        "# edit by rerunning it, or by hand with a note. Read by data/routes/manifest.toml (peak_lists).",
        "#",
        f"# List: {source_note}",
        "# Summit points: Canadian Geographical Names Database (CGNDB), Natural Resources Canada,",
        "# Open Government Licence - Canada; moved to the highest MRDEM-30 cell within 300 m of the name",
        "# point. dem_elev_m is that cell's height: a 30 m DEM reads summits low.",
        f"# Retrieved {retrieved}. Method {METHOD_VERSION}.",
        "",
        "[catalogue]",
        f"method_version = {_toml_str(METHOD_VERSION)}",
        f"retrieved = {_toml_str(retrieved)}",
        f"list_source = {_toml_str(source_note)}",
        "",
    ]
    for rid, (rname, anchor) in REGION_ANCHORS.items():
        if rid in used:
            out += ["[[regions]]", f"region_id = {_toml_str(rid)}", f"name = {_toml_str(rname)}",
                    "backfill_days = 7", f"notes = {_toml_str('nearest-anchor group around ' + anchor + ' (D77)')}", ""]
    for r in rows:
        out += ["[[peaks]]", f"peak_id = {_toml_str(r.peak_id)}", f"name = {_toml_str(r.name)}",
                f"list_order = {r.order}", "is_11000er = true"]
        if r.region_id:
            out.append(f"region_id = {_toml_str(r.region_id)}")
        if r.cgndb_id:
            out += [f"cgndb_id = {_toml_str(r.cgndb_id)}", f"cgndb_lat = {r.cgndb_lat}", f"cgndb_lon = {r.cgndb_lon}"]
        if r.summit_lat is not None:
            out += [f"summit_lat = {r.summit_lat:.6f}", f"summit_lon = {r.summit_lon:.6f}"]
            src = f"CGNDB {r.cgndb_id}" + (f", moved {r.snap_m:.0f} m to the MRDEM-30 high point" if r.snap_m is not None else "")
            out.append(f"summit_source = {_toml_str(src + ', retrieved ' + retrieved)}")
        if r.dem_elev_m is not None:
            out += [f"published_elev_m = {round(r.dem_elev_m)}",
                    f"elev_source = {_toml_str('MRDEM-30 high point (30 m DEM reads summits low; not a published height)')}"]
        if r.needs_summit_point:
            out.append("needs_summit_point = true")
        if r.flags:
            out.append(f"flags = [{', '.join(_toml_str(f) for f in r.flags)}]")
        if r.note:
            out.append(f"notes = {_toml_str(r.note)}")
        out.append("")
    return "\n".join(out)
