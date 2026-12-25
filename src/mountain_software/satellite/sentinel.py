"""One morning of Sentinel-2 L2A snow cover on a summit-centred 10 m grid.

Dozier (1989) exploits bright visible and dark shortwave infrared snow.
NDSI_MIN and GREEN_MIN follow the 0.4 NDSI and 10% green screens in Hall
et al. (2002, MODIS snow-cover products). A small denominator alone can
produce high NDSI. Gascoin et al. (2019, Theia Snow, doi:10.5194/essd-11-493-2019)
also use visible brightness with NDSI. This simpler rule has no terrain
illumination correction or snowline refinement. DARK_MAX is a local heuristic
for deep shadow, not a published or calibrated threshold, and so is
CLOUD_GREEN_MIN for thin cloud (chosen by eye on Athabasca, 8 April 2026). SCL often calls
sunlit snow cloud and vice versa. SCL and SWIR are 20 m samples repeated
on the 10 m grid. Mixed pixels, ice and changing light can mimic change.
"""

from __future__ import annotations

import io
import json
import os
import re
import sqlite3
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import rasterio
import requests
from PIL import Image
from rasterio.transform import from_bounds
from rasterio.vrt import WarpedVRT
from rasterio.warp import reproject

from ..terrain import dem, features
from ..weather.openmeteo import utc_iso

METHOD_VERSION = "s2-snow-v1"
SEARCH = "https://earth-search.aws.element84.com/v1/search"
COLLECTION = "sentinel-2-l2a"
USER_AGENT = "mountain-software research pipeline (non-commercial)"
ROOT = Path(__file__).resolve().parents[3]
SHAPE = (600, 600)
NDSI_MIN = 0.4
GREEN_MIN = 0.10
DARK_MAX = 0.04
CLOUD_GREEN_MIN = 0.35  # brighter than Rockies limestone, yet bright in SWIR too: haze or thin cloud that SCL missed
SECTORS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


@dataclass
class Report:
    """Requests count STAC pages and band reads, not individual COG byte ranges."""

    rows_written: int = 0
    requests: int = 0
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def reflectance(dn, properties):
    """Baseline 04.00 introduced the shift. Earth Search may already remove it."""
    baseline = float(properties.get("s2:processing_baseline") or 0)
    applied = properties.get("earthsearch:boa_offset_applied")
    shifted = not applied and (baseline >= 4 or (not baseline and applied is False))
    return np.maximum(dn.astype("float32") - (1000 if shifted else 0), 0) / 10000


def _usable(scl):
    # Exclude missing, defective, cloud shadow, water and all three cloud types.
    return np.isin(scl, (2, 4, 5, 7, 11))


def classify(green, red, swir16, scl):
    """Reflectance fractions in, uint8 out. 0 masked, 1 snow, 2 bare, 3 shadow."""
    den = green + swir16
    ndsi = np.divide(green - swir16, den, out=np.zeros_like(den, dtype=float), where=den > 0)
    # Allow float32 roundoff at exactly 0.4 (for example 7000 and 3000 DN).
    snow = (ndsi >= NDSI_MIN - np.finfo("float32").eps) & (green >= GREEN_MIN)
    shadow = (scl == 2) | ((green <= DARK_MAX) & (red <= DARK_MAX))
    haze = ~snow & (green >= CLOUD_GREEN_MIN)
    result = np.where(shadow, 3, np.where(snow, 1, 2))
    return np.where(_usable(scl) & ~haze & np.isfinite(den + red), result, 0).astype("uint8")


def _session():
    session = requests.Session()
    session.trust_env = False
    session.headers["User-Agent"] = USER_AGENT
    return session


def _request(session, method, url, **kwargs):
    for attempt in range(2):
        try:
            with session.request(method, url, timeout=60, stream=True, **kwargs) as response:
                response.raise_for_status()
                if method == "GET" and response.status_code != 206:
                    raise OSError("server did not return a COG range")
                # Read here so the retry also covers interrupted bodies.
                return response.headers, response.content
        except requests.RequestException:
            if attempt:
                raise


def _search(body):
    with _session() as session:
        _, content = _request(session, "POST", SEARCH, json=body)
        return json.loads(content)


def _items(body, search, report):
    seen = set()
    while True:
        report.requests += 1
        page = search(body)
        yield from page["features"]
        link = next((x for x in page.get("links", []) if x["rel"] == "next"), None)
        if not link:
            return
        body = {**body, **link["body"]} if link.get("merge") else link["body"]
        key = str(body)
        if key in seen:
            raise ValueError("repeated STAC page")
        seen.add(key)


class _Ranges(io.RawIOBase):
    """Seekable HTTPS ranges for Windows sessions where Schannel cannot start."""

    def __init__(self, session, url):
        self.session, self.url = session, url
        self.pos = self.start = 0
        self.length = None
        self.block = b""

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        if whence == 2 and self.length is None:
            self.read(1)
        self.pos = (0, self.pos, self.length)[whence] + offset
        return self.pos

    def read(self, n=-1):
        if self.length is not None and self.pos >= self.length:
            return b""
        if n < 0:
            raise OSError("expected a bounded COG read")
        if self.pos < self.start or self.pos + n > self.start + len(self.block):
            end = self.pos + max(65536, n) - 1
            headers, data = _request(self.session, "GET", self.url,
                                     headers={"Range": f"bytes={self.pos}-{end}"})
            span = headers.get("Content-Range", "")
            if not span.startswith(f"bytes {self.pos}-"):
                raise OSError("server did not return the requested COG range")
            self.length = int(span.split("/")[-1])
            self.start, self.block = self.pos, data
        i = self.pos - self.start
        data = self.block[i:i + n]
        self.pos += len(data)
        return data


def _read(href, bounds, crs, shape):
    if not href.startswith("https://sentinel-cogs.s3.us-west-2.amazonaws.com/"):
        raise ValueError("unexpected Sentinel COG host")
    height, width = shape
    transform = from_bounds(*bounds, width, height)
    # One serial stream per band. WarpedVRT pads off-tile pixels with zero.
    with rasterio.Env(**dem._gdal_env(), GDAL_HTTP_USERAGENT=USER_AGENT,
                      GDAL_HTTP_MULTIRANGE="SERIAL", GDAL_HTTP_MAX_RETRY="1",
                      GDAL_HTTP_RETRY_DELAY="1"), _session() as session:
        try:
            src = rasterio.open("/vsicurl/" + href)
        except rasterio.errors.RasterioIOError as exc:
            if "SEC_E_NO_CREDENTIALS" not in str(exc):
                raise

            def opener(path, mode="rb"):
                if str(path) != "band.tif":
                    raise FileNotFoundError(path)
                return _Ranges(session, href)

            src = rasterio.open("band.tif", opener=opener)
        with src, WarpedVRT(src, crs=crs, transform=transform, width=width,
                            height=height, nodata=0) as window:
            return window.read(1)


def _grid(item, lon, lat):
    props = item["properties"]
    crs = props.get("proj:code") or f"EPSG:{props['proj:epsg']}"
    (x,), (y,) = dem.project_points([lon], [lat], crs)
    # Sentinel UTM tile origins are multiples of ten metres.
    x, y = round(x / 10) * 10, round(y / 10) * 10
    return (x - 3000, y - 3000, x + 3000, y + 3000), crs


def _write_files(raw_dir, peak, scene, classes, rgb, bounds, crs):
    for part in (peak, scene):
        if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", part):
            raise ValueError("invalid peak or scene identifier")
    folder = Path(raw_dir) / peak
    folder.mkdir(parents=True, exist_ok=True)
    tif = folder / f"{scene}_class.tif"
    jpg = folder / f"{scene}_rgb.jpg"
    height, width = classes.shape
    with NamedTemporaryFile(dir=folder, delete=False) as tmp:
        tmp_tif = Path(tmp.name)
    with rasterio.open(tmp_tif, "w", driver="GTiff", dtype="uint8", nodata=0,
                       width=width, height=height, count=1, compress="deflate",
                       transform=from_bounds(*bounds, width, height), crs=crs) as dst:
        dst.write(classes, 1)
        dst.update_tags(method_version=METHOD_VERSION, scene_id=scene)
    # Shared channel stretch preserves colour and reserves headroom for bright slopes.
    white = max(1.0, float(np.percentile(rgb, 99.8)))
    preview = (255 * np.clip(rgb / white, 0, 1) ** 0.65).astype("uint8")
    with NamedTemporaryFile(dir=folder, delete=False) as tmp:
        Image.fromarray(preview).save(tmp, format="JPEG", quality=85, optimize=True)
        tmp_jpg = Path(tmp.name)
    tmp_tif.replace(tif)
    tmp_jpg.replace(jpg)
    return tuple(Path(os.path.relpath(path)).as_posix() for path in (tif, jpg))


def _passes(items, peak, stored):
    lon, lat = peak["summit_lon"], peak["summit_lat"]
    groups = defaultdict(dict)
    times = {}
    latest = {}
    stored_times = set(stored.values())
    skip = set()
    for item in items:
        west, south, east, north = item.get("bbox", (-180, -90, 180, 90))
        if not (west <= lon <= east and south <= lat <= north):
            continue
        props = item["properties"]
        stamp = utc_iso(datetime.fromisoformat(props["datetime"]))
        # Adjacent granules may have distinct tile-centre times in one datatake.
        key = times.setdefault(stamp, props.get("s2:datatake_id") or stamp)
        if item["id"] in stored or stamp in stored_times:
            skip.add(key)
        if (props.get("eo:cloud_cover") or 0) <= 95:
            groups[key][item["id"]] = item
            latest[key] = max(latest.get(key, stamp), stamp)
    for key in sorted(groups, key=latest.get, reverse=True):
        if key not in skip:
            yield list(groups[key].values())


def _best_tile(candidates, peak, read, report):
    best = None
    rank = (0, 0)
    for item in candidates:
        bounds, crs = _grid(item, peak["summit_lon"], peak["summit_lat"])
        report.requests += 1
        scl = read(item["assets"]["scl"]["href"], bounds, crs, SHAPE)
        valid = np.count_nonzero((scl != 0) & (scl != 1))
        if valid < 0.9 * scl.size:
            continue
        usable = np.count_nonzero(_usable(scl))
        if (valid, usable) > rank:
            rank = valid, usable
            best = item, bounds, crs, scl, 100 * usable / scl.size
    return best


def _store(conn, peak_id, tile, raw_dir, read, report):
    item, bounds, crs, scl, usable = tile
    scene, props = item["id"], item["properties"]
    snow = bare = shadow = tif = jpg = None
    if usable >= 30:
        def band(name):
            dn = read(item["assets"][name]["href"], bounds, crs, SHAPE)
            return reflectance(dn, props)

        names = ("green", "red", "blue", "swir16")
        report.requests += len(names)
        if read is _read:
            with ThreadPoolExecutor(max_workers=4) as pool:
                green, red, blue, swir = pool.map(band, names)
        else:
            green, red, blue, swir = map(band, names)
        classes = classify(green, red, swir, scl)
        counts = np.bincount(classes.ravel(), minlength=4)
        snow, bare, shadow = (100 * counts[1:] / classes.size).tolist()
        usable = 100 * int(counts[1:].sum()) / classes.size
        rgb = np.stack((red, green, blue), axis=-1)
        tif, jpg = _write_files(raw_dir, peak_id, scene, classes, rgb, bounds, crs)

    acquired = utc_iso(datetime.fromisoformat(props["datetime"]))
    url = f"{SEARCH.removesuffix('/search')}/collections/{COLLECTION}/items/{scene}"
    with conn:
        conn.execute(
            """INSERT INTO satellite_scenes
               (peak_id, scene_id, acquired_utc, usable_pct, snow_pct, bare_pct, shadow_pct,
                class_path, image_path, source_url, fetched_utc, method_version)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(peak_id, scene_id) DO UPDATE SET
                 acquired_utc=excluded.acquired_utc, usable_pct=excluded.usable_pct,
                 snow_pct=excluded.snow_pct, bare_pct=excluded.bare_pct, shadow_pct=excluded.shadow_pct,
                 class_path=excluded.class_path, image_path=excluded.image_path,
                 source_url=excluded.source_url, fetched_utc=excluded.fetched_utc,
                 method_version=excluded.method_version""",
            (peak_id, scene, acquired, usable, snow, bare, shadow, tif, jpg, url,
             utc_iso(datetime.now(UTC)), METHOD_VERSION))
    report.rows_written += 1


def collect(conn: sqlite3.Connection, *, days=10, now=None, peaks=None, search=None, read=None,
            raw_dir=Path("data/raw/sentinel2"), report=None, max_scenes=None) -> Report:
    """Search each small group once. Limit new rows across peaks, newest pass first per peak.

    Inject search(body) returning a STAC page and read(href, bounds, crs, shape)
    returning raw digital numbers on the requested grid, padded with zero.
    """
    report = report or Report()
    search, read = search or _search, read or _read
    end = now or datetime.now(UTC)
    start = end - timedelta(days=days)
    if isinstance(peaks, str):
        peaks = [peaks]
    selected = None if peaks is None else set(peaks)
    groups = defaultdict(list)
    for p in conn.execute("""SELECT peak_id, summit_lon, summit_lat FROM peaks
                             WHERE summit_lat IS NOT NULL AND summit_lon IS NOT NULL
                             ORDER BY peak_id"""):
        if selected is None or p["peak_id"] in selected:
            groups[round(p["summit_lon"]), round(p["summit_lat"])].append(p)
    initial = report.rows_written
    for group in groups.values():
        if max_scenes is not None and report.rows_written - initial >= max_scenes:
            return report
        xs = [p["summit_lon"] for p in group]
        ys = [p["summit_lat"] for p in group]
        body = dict(collections=[COLLECTION], datetime=f"{utc_iso(start)}/{utc_iso(end)}",
                    bbox=[min(xs) - .05, min(ys) - .03, max(xs) + .05, max(ys) + .03], limit=100)
        try:
            items = list(_items(body, search, report))
        except Exception as exc:
            report.errors.append(f"Earth Search {body['bbox']}: {exc}")
            continue
        for p in group:
            pid = p["peak_id"]
            stored = dict(conn.execute("""SELECT scene_id, acquired_utc FROM satellite_scenes
                                          WHERE peak_id=? AND method_version=?""", (pid, METHOD_VERSION)))
            try:
                passes = list(_passes(items, p, stored))
            except (KeyError, TypeError, ValueError) as exc:
                report.errors.append(f"{pid} STAC metadata: {exc}")
                continue
            for candidates in passes:
                if max_scenes is not None and report.rows_written - initial >= max_scenes:
                    return report
                try:
                    tile = _best_tile(candidates, p, read, report)
                    if tile is not None:
                        _store(conn, pid, tile, raw_dir, read, report)
                except Exception as exc:
                    report.errors.append(f"{pid} {candidates[0]['id']}: {exc}")
    return report


def _path(stored):
    path = Path(stored.replace("\\", "/"))
    return path if path.is_absolute() or path.exists() else ROOT / path


def _terrain(conn, peak_id, target):
    row = conn.execute(
        """SELECT d.path, d.sha256, k.summit_lat, k.summit_lon FROM peak_terrain_features f
           JOIN dem_sources d ON d.dem_id=f.dem_id JOIN peaks k ON k.peak_id=f.peak_id
           WHERE f.peak_id=? ORDER BY f.dem_id DESC LIMIT 1""", (peak_id,)).fetchone()
    if row is None or not _path(row["path"]).is_file():
        return None
    grid = dem.read_grid(_path(row["path"]))
    if grid.meta["sha256"] != row["sha256"]:
        return None
    cv = dem.convergence_deg([row["summit_lon"]], [row["summit_lat"]], grid.crs)[0]
    slope, aspect = features.slope_aspect_horn(grid.z, grid.res_m)

    def align(values):
        # Nearest neighbour preserves sector boundaries, including the 359/0 wrap.
        result = np.empty(target.shape, dtype="float32")
        reproject(values, result, src_transform=rasterio.Affine(*grid.transform),
                  src_crs=grid.crs, src_nodata=np.nan, dst_nodata=np.nan,
                  dst_transform=target.transform, dst_crs=target.crs)
        return result

    return align(slope), align(features.grid_to_true_deg(aspect, cv))


def change(conn: sqlite3.Connection, peak_id: str) -> dict | None:
    """Compare the latest two passes with at least 60% usable pixels.

    Both fractions use the count of comparable pixels in their own group.
    With terrain, require known slope <=55 degrees. Flat land contributes
    only to the overall result. Without terrain, no slope filter is possible.
    """
    rows = conn.execute(
        """SELECT acquired_utc, class_path FROM satellite_scenes
           WHERE peak_id=? AND method_version=? AND usable_pct>=60 AND class_path IS NOT NULL
           ORDER BY acquired_utc DESC LIMIT 2""", (peak_id, METHOD_VERSION)).fetchall()
    if len(rows) < 2:
        return None
    newer, older = rows
    end, start = (datetime.fromisoformat(r["acquired_utc"]) for r in rows)
    if end - start > timedelta(days=60) or not all(_path(r["class_path"]).is_file() for r in rows):
        return None
    with rasterio.open(_path(newer["class_path"])) as target, \
            rasterio.open(_path(older["class_path"])) as source:
        new = target.read(1)
        with WarpedVRT(source, crs=target.crs, transform=target.transform,
                       width=target.width, height=target.height, nodata=0) as aligned:
            old = aligned.read(1)
        terrain = _terrain(conn, peak_id, target)

    common = ((old == 1) | (old == 2)) & ((new == 1) | (new == 2))
    became_bare = (old == 1) & (new == 2)
    became_snow = (old == 2) & (new == 1)

    def stats(mask):
        count = int(np.count_nonzero(mask))
        bare = int(np.count_nonzero(mask & became_bare))
        snow = int(np.count_nonzero(mask & became_snow))
        return dict(pixels=count, newly_bare_pixels=bare, newly_snow_pixels=snow,
                    newly_bare_pct=100 * bare / count if count else None,
                    newly_snow_pct=100 * snow / count if count else None)

    aspects = {}
    if terrain is not None:
        slope, aspect = terrain
        common &= slope <= 55
        sector = ((aspect + 22.5) % 360) // 45
        aspects = {name: stats(common & (sector == i)) for i, name in enumerate(SECTORS)}
    return dict(older=older["acquired_utc"], newer=newer["acquired_utc"],
                overall=stats(common), aspects=aspects)

