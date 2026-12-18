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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--manifest", default=str(ROOT / "data/routes/manifest.toml"))
    ap.add_argument("--out", default=str(ROOT / "tests/fixtures/avcan"))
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
    for name, data in trimmed.items():
        (out / name).write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ")
    print(f"captured {stamp}: {len(keep)} areas, {len(trimmed['products.json'])} products -> {out}")
    for area_id, peaks in keep.items():
        print(f"  {area_id[:12]}...  peaks {', '.join(peaks)}")
    if missing:
        print(f"  peaks outside every area: {', '.join(missing)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
