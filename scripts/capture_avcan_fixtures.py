"""Capture small, trimmed Avalanche Canada test fixtures (run on McKinley's PC).

api.avalanche.ca is blocked from cloud sessions, so this runs locally:

    uv run python scripts/capture_avcan_fixtures.py

It fetches the live forecast areas, metadata and products, keeps only the
forecast areas that contain a manifest peak's summit point (the study areas),
and strips every product down to the fields the parser reads: ids, link,
owner name, issue time, valid time, time zone and title. Forecast text,
highlights, problems, danger ratings, notifications and media are removed,
because Avalanche Canada's terms do not allow republishing them. The result
goes to tests/fixtures/avcan/, which is committed.
"""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from mountain_software.avcan.areas import majority_area, point_in_geometry  # noqa: E402
from mountain_software.catalogue.peaks import summit_grid  # noqa: E402
from mountain_software.avcan.client import AREAS_URL, METADATA_URL, PRODUCTS_URL, http_fetch  # noqa: E402
from mountain_software.avcan.min import LIST_URL, WIND_FIELDS  # noqa: E402

KEEP_REPORT = ("id", "dateIssued", "validUntil", "timezone", "title")


def trim_product(p: dict) -> dict:
    return {
        "id": p["id"],
        "slug": p.get("slug"),
        "url": p["url"],
        "type": p["type"],
        "area": {"id": p["area"]["id"]},
        "owner": {k: (p.get("owner") or {}).get(k) for k in ("value", "display")},
        "report": {k: (p.get("report") or {}).get(k) for k in KEEP_REPORT},
    }


def trim_metadata(m: dict) -> dict:
    return {
        "product": {k: (m.get("product") or {}).get(k) for k in ("id", "type", "title")},
        "area": {k: (m.get("area") or {}).get(k) for k in ("id", "name", "bbox")},
    }


def study_area_ids(areas: dict, summits: list[tuple[str, float, float]]) -> dict[str, list[str]]:
    """area_id -> peaks, using the same summit-grid majority rule as avcan.areas.map_peaks."""

    def area_of(lat: float, lon: float):
        return next((f["id"] for f in sorted(areas["features"], key=lambda f: f["id"])
                     if point_in_geometry(lon, lat, f["geometry"])), None)

    out: dict[str, list[str]] = {}
    for pid, lat, lon in summits:
        area_id, _ = majority_area([(p.lat, p.lon) for p in summit_grid(lat, lon)], area_of)
        if area_id:
            out.setdefault(area_id, []).append(pid)
    return out


def min_window(start: str, end: str) -> list[dict]:
    items, page = [], 1
    while True:
        d = json.loads(http_fetch(f"{LIST_URL}?fromdate={start}&todate={end}&pagesize=200&page={page}"))
        items += d["items"]["data"]
        if page >= d["totalPages"]:
            return items
        page += 1


def trim_min(items: list[dict], summits: list[tuple[str, float, float]], n_inside: int = 6, n_outside: int = 2):
    """Pick reports near the study peaks (preferring ones with wind fields) plus a few far away; scrub them.

    Ids become fixture-NNNN, handles fixture-user-N, titles 'Fixture report N'; coordinates are
    rounded to 3 decimals (about 100 m); user ids, free text and photo links are dropped; only
    the wind-related observation fields the parser reads are kept.
    """

    def near(i):
        lat, lon = i["location"]["latitude"], i["location"]["longitude"]
        return any(abs(lat - la) < 0.25 and abs(lon - lo) < 0.35 for _, la, lo in summits)

    inside = [i for i in items if near(i)]
    outside = [i for i in items if not near(i)]
    details = {i["id"]: json.loads(http_fetch(f"{LIST_URL}/{i['id']}")) for i in inside[:25]}

    def windy(i):
        return sum(1 for t, names in WIND_FIELDS.items() for n in names
                   if (details[i["id"]].get("observations") or {}).get(t, {}).get(n))

    chosen = sorted((i for i in inside if i["id"] in details), key=windy, reverse=True)[:n_inside] + outside[:n_outside]
    out_items, out_details = [], {}
    for k, i in enumerate(chosen, 1):
        fid = f"fixture-{k:04d}"
        out_items.append({
            "id": fid, "title": f"Fixture report {k}", "datetime": i["datetime"], "tags": i.get("tags", []),
            "username": f"fixture-user-{k}", "region": i.get("region"),
            "location": {"latitude": round(i["location"]["latitude"], 3), "longitude": round(i["location"]["longitude"], 3)},
            "observations": i.get("observations", {}), "imageCount": i.get("imageCount", 0),
        })
        if i["id"] in details:
            d = details[i["id"]]
            obs = {t: {n: v for n, v in (d.get("observations") or {}).get(t, {}).items() if n in names}
                   for t, names in WIND_FIELDS.items() if t in (d.get("observations") or {})}
            out_details[fid] = {
                "submissionID": fid, "username": f"fixture-user-{k}", "title": f"Fixture report {k}",
                "submissionDatetime": d.get("submissionDatetime"), "datetime": d.get("datetime"),
                "location": out_items[-1]["location"], "imageCount": d.get("imageCount", 0), "observations": obs,
            }
    page = {"cacheKey": "", "itemCount": len(out_items), "page": 1, "pageSize": 200, "totalPages": 1,
            "items": {"data": out_items, "metadata": {}}}
    return page, out_details


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--manifest", default=str(ROOT / "data/routes/manifest.toml"))
    ap.add_argument("--out", default=str(ROOT / "tests/fixtures/avcan"))
    ap.add_argument("--min-from", default="2025-12-01", help="MIN window start (a busy winter month)")
    ap.add_argument("--min-to", default="2025-12-31", help="MIN window end (at most 31 days after --min-from)")
    a = ap.parse_args(argv)
    manifest = tomllib.loads(Path(a.manifest).read_text(encoding="utf-8"))
    summits = [(p["peak_id"], p["summit_lat"], p["summit_lon"]) for p in manifest.get("peaks", []) if "summit_lat" in p]

    areas = json.loads(http_fetch(AREAS_URL))
    metadata = json.loads(http_fetch(METADATA_URL))
    products = json.loads(http_fetch(PRODUCTS_URL))
    keep = study_area_ids(areas, summits)
    missing = [pid for pid, _, _ in summits if not any(pid in v for v in keep.values())]

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    trimmed = {
        "areas.json": {
            "type": "FeatureCollection",
            "features": [
                {"id": f["id"], "type": "Feature", "bbox": f.get("bbox"), "geometry": f["geometry"],
                 "properties": {"id": f["id"], "centroid": (f.get("properties") or {}).get("centroid")}}
                for f in areas["features"] if f["id"] in keep
            ],
        },
        "metadata.json": [trim_metadata(m) for m in metadata if (m.get("area") or {}).get("id") in keep],
        "products.json": [trim_product(p) for p in products if p.get("area", {}).get("id") in keep],
    }
    min_page, min_details = trim_min(min_window(a.min_from, a.min_to), summits)
    trimmed["min_list.json"] = min_page
    trimmed["min_details.json"] = min_details
    for name, data in trimmed.items():
        (out / name).write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ")
    print(f"captured {stamp}: {len(keep)} areas, {len(trimmed['products.json'])} products, "
          f"{len(min_page['items']['data'])} MIN reports ({len(min_details)} with details) -> {out}")
    for area_id, peaks in keep.items():
        print(f"  {area_id[:12]}...  peaks {', '.join(peaks)}")
    if missing:
        print(f"  peaks outside every area: {', '.join(missing)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
