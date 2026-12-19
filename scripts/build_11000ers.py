"""Build data/peaks/11000ers.toml (P5-05, D77).

    uv run python scripts/build_11000ers.py [--names PATH] [--out PATH]

--names: McKinley's list, either the archived site's src/data/peaks.ts (default: the
mckinley-11000ers repository next to this one) or a text file with one name per line.
CGNDB answers are cached in data/raw/cgndb/ and DEM windows in data/raw/dem/ (both
git-ignored), so a rerun makes no network calls. Network: geogratis.gc.ca (CGNDB) and the
MRDEM-30 cloud-optimised GeoTIFF, one request per peak, one second apart.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from mountain_software.catalogue import elevenk as ek  # noqa: E402
from mountain_software.terrain import dem as demmod  # noqa: E402

CGNDB = "https://geogratis.gc.ca/services/geoname/en/geonames.json?"
RAW = ROOT / "data/raw/cgndb"
UA = {"User-Agent": "mountain-software/0.1 (research; https://github.com/mckinleytysdal/mountain-software-vo1)"}


def read_names(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".ts":
        return re.findall(r"^\s*'([^']+)',\s*$", text, flags=re.M)
    return [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]


def lookup(name: str) -> list[dict]:
    RAW.mkdir(parents=True, exist_ok=True)
    f = RAW / (re.sub(r"\W+", "_", name).strip("_").lower() + ".json")
    if not f.exists():
        req = urllib.request.Request(CGNDB + urllib.parse.urlencode({"q": name}), headers=UA)
        f.write_bytes(urllib.request.urlopen(req, timeout=60).read())
        time.sleep(1.0)
    return json.loads(f.read_text(encoding="utf-8"))["items"]


def dem_check(lat: float, lon: float):
    from rasterio.warp import transform

    pad = 0.015  # about 1.1 km of latitude
    west, east = lon - pad / 0.6, lon + pad / 0.6
    path = demmod.fetch_window(west, lat - pad, east, lat + pad, name=f"summit_{lat:.4f}_{lon:.4f}")
    grid = demmod.read_grid(path)
    (x,), (y,) = demmod.project_points([lon], [lat], grid.crs)
    row, col = grid.rowcol(x, y)
    near = ek.high_point(grid.z, grid.res_m, row, col, ek.SNAP_M)
    wide = ek.high_point(grid.z, grid.res_m, row, col, ek.SEARCH_M)
    if near is None:
        return None
    r, c = int(round(row)) + near.drow, int(round(col)) + near.dcol
    a, _, x0, _, e, y0 = grid.transform
    cx, cy = x0 + a * (c + 0.5), y0 + e * (r + 0.5)
    (slon,), (slat,) = transform(grid.crs, "EPSG:4326", [cx], [cy])
    higher = wide is not None and wide.elev_m > near.elev_m + 10 and wide.dist_m > ek.SNAP_M
    return slat, slon, near.elev_m, near.dist_m, higher


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--names", type=Path, default=ROOT.parent / "mckinley-11000ers/src/data/peaks.ts")
    ap.add_argument("--out", type=Path, default=ROOT / "data/peaks/11000ers.toml")
    ap.add_argument("--no-dem", action="store_true", help="skip the DEM check (summit = CGNDB name point)")
    args = ap.parse_args()
    names = read_names(args.names)
    print(f"{len(names)} names from {args.names}")
    rows = ek.build(names, lookup, None if args.no_dem else dem_check)
    retrieved = datetime.now(UTC).date().isoformat()
    note = ("McKinley's own list of the 58 Canadian Rockies 11,000ers (his site rockies11000ers.com; "
            "list file src/data/peaks.ts of github.com/mckinleytysdal/mckinley-11000ers)")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(ek.to_toml(rows, note, retrieved), encoding="utf-8", newline="\n")
    print(f"wrote {args.out}: {sum(r.summit_lat is not None for r in rows)} placed, "
          f"{sum(r.needs_summit_point for r in rows)} need a summit point")
    for r in rows:
        extra = f"snap {r.snap_m:.0f} m, DEM {r.dem_elev_m:.0f} m" if r.snap_m is not None else ""
        print(f"  {r.peak_id:32} {r.region_id or '-':12} {extra:26} {'; '.join(r.flags)} {r.note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
