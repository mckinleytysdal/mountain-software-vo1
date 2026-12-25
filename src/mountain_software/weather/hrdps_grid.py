"""Canada's 2.5 km weather model over the whole Rockies, straight from the source (P6-14).

Environment and Climate Change Canada (ECCC) publishes each HRDPS run as one small file per
field and hour. Its usage policy asks regular users to wait for announcements (AMQPS) instead of
listing folders, so a named queue on ECCC's server keeps the announcements for us, also while the
PC is off (up to ``QUEUE_KEEP_H``). ``collect`` empties that queue: for every wanted file it
downloads, cuts out the Rockies, and keeps a small part file. When all fields of one hour are
there, they become one GeoTIFF with 16-bit numbers and one row in ``hrdps_grids``.

Analogy: a mailbox. The post office (ECCC) drops a card for every parcel; we empty the box now
and then, and a card is only thrown away after its parcel is on the shelf.

A repeated announcement or an interrupted run changes nothing: finished hours are skipped and a
part file is only renamed into place when it is complete.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
import uuid
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np

METHOD_VERSION = "hrdps-grid-v1"
SOURCE_ID = "eccc_hrdps_grid"
BROKER = "dd.weather.gc.ca"
EXCHANGE = "xpublic"
BINDING = "v02.post.*.WXO-DD.model_hrdps.continental.#"
QUEUE_KEEP_H = 72
USER_AGENT = "mountain-software research pipeline (non-commercial)"
RAW_DIR = Path("data/raw/hrdps")
MAX_LEAD_H = 48
CONNECTIONS = 4
MIN_FREE_GB = 50

# West, south, east, north: Rockies from the US border to north of Mount Robson.
BBOX = (-120.6, 49.0, -113.6, 54.0)
LEVELS = (850, 800, 750, 700, 650, 600, 550)
FIELDS = tuple(f"{v}_ISBL_{p:04d}" for p in LEVELS for v in ("WIND", "WDIR", "TMP", "HGT")) + (
    "WIND_AGL-10m", "WDIR_AGL-10m", "GUST_AGL-10m", "TMP_AGL-2m", "WEASN-Accum1h_Sfc", "SNOD_Sfc")
NAME = re.compile(r"(\d{8}T\d{2})Z_MSC_HRDPS_(.+)_RLatLon0\.0225_PT(\d{3})H\.grib2$")
NODATA = -32768


def scale(name: str) -> float:
    """Stored whole number = value * scale. Wind 0.1 m/s, temperature 0.1 C, snow 0.01 of its unit."""
    if name.startswith(("WIND", "GUST", "TMP")):
        return 10.0
    if name.startswith(("WDIR", "HGT")):
        return 1.0
    return 100.0


@dataclass
class Report:
    rows_written: int = 0
    requests: int = 0
    megabytes: float = 0.0
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Post:
    """One announced file."""

    url: str
    issue: datetime
    lead: int
    field: str


def parse_url(url: str) -> Post | None:
    """The wanted file behind an announcement, or None. Only ECCC's own hosts are accepted."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    m = NAME.search(parts.path)
    if parts.scheme != "https" or not (host == "weather.gc.ca" or host.endswith(".weather.gc.ca")) or m is None:
        return None
    stamp, name, lead = m.group(1), m.group(2), int(m.group(3))
    if name not in FIELDS or lead > MAX_LEAD_H:
        return None
    return Post(url, datetime.strptime(stamp, "%Y%m%dT%H").replace(tzinfo=UTC), lead, name)


def parse_message(body: bytes) -> Post | None:
    """A Sarracenia v02 announcement: '<time> <base url> <path>'."""
    words = body.decode("utf-8", "replace").split()
    return parse_url(words[1].rstrip("/") + "/" + words[2].lstrip("/")) if len(words) >= 3 else None


def direct_posts(issue: datetime, leads: Iterable[int]) -> list[Post]:
    """Addresses of one run, for a first test or to fill one gap by hand (not for regular use)."""
    out = []
    for lead in leads:
        for name in FIELDS:
            if lead == 0 and name.startswith(("GUST", "WEASN")):
                continue
            out.append(Post(
                f"https://dd.weather.gc.ca/{issue:%Y%m%d}/WXO-DD/model_hrdps/continental/2.5km/{issue:%H}/{lead:03d}/"
                f"{issue:%Y%m%dT%H}Z_MSC_HRDPS_{name}_RLatLon0.0225_PT{lead:03d}H.grib2", issue, lead, name))
    return out


def expected(lead: int) -> tuple[str, ...]:
    """Fields one hour must have. Hour 0 has no gust or snowfall of the past hour."""
    return tuple(f for f in FIELDS if lead > 0 or not f.startswith(("GUST", "WEASN")))


def download(url: str) -> bytes:
    import requests

    for attempt in range(2):
        try:
            r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=60)
            r.raise_for_status()
            return r.content
        except requests.RequestException:
            if attempt:
                raise
            time.sleep(3)
    raise AssertionError("unreachable")


def crop(grib: bytes) -> tuple[np.ndarray, str, tuple]:
    """The Rockies part of one file, with its CRS (as WKT) and transform."""
    from rasterio.io import MemoryFile
    from rasterio.warp import transform_bounds
    from rasterio.windows import Window, from_bounds

    with MemoryFile(grib) as mem, mem.open() as src:
        box = transform_bounds("EPSG:4326", src.crs, *BBOX, densify_pts=41)
        w = from_bounds(*box, transform=src.transform)
        col, row = int(np.floor(w.col_off)), int(np.floor(w.row_off))
        win = Window(col, row, int(np.ceil(w.col_off + w.width)) - col, int(np.ceil(w.row_off + w.height)) - row)
        a = src.read(1, window=win).astype("float32")
        if src.nodata is not None:
            a[a == src.nodata] = np.nan
        return a, src.crs.to_wkt(), tuple(src.window_transform(win))[:6]


def pack(a: np.ndarray, name: str) -> np.ndarray:
    q = np.round(a * scale(name))
    ok = np.isfinite(q)
    return np.where(ok, np.clip(np.where(ok, q, 0), NODATA + 1, 32767), NODATA).astype("int16")


def _hour_dir(raw_dir: Path, issue: datetime) -> Path:
    return raw_dir / f"{issue:%Y}" / f"{issue:%m}" / f"{issue:%Y%m%dT%H}Z"


def _stamp(t: datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def store_part(post: Post, raw_dir: Path, get: Callable[[str], bytes]) -> int:
    """Download one file and keep its Rockies part. Returns the bytes downloaded (0: already there)."""
    folder = _hour_dir(raw_dir, post.issue) / f"parts_{post.lead:03d}"
    out = folder / f"{post.field}.npz"
    if out.is_file():
        return 0
    data = get(post.url)
    a, wkt, tr = crop(data)
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f"{uuid.uuid4().hex}.tmp"
    with tmp.open("wb") as f:
        np.savez(f, q=pack(a, post.field), wkt=np.array(wkt), tr=np.array(tr, dtype="float64"))
    tmp.replace(out)
    return len(data)


def finish_hour(conn: sqlite3.Connection, issue: datetime, lead: int, raw_dir: Path, now: datetime) -> bool:
    """When every field is there: one GeoTIFF, one row, and the parts are cleared. False if fields are missing."""
    import rasterio

    folder = _hour_dir(raw_dir, issue) / f"parts_{lead:03d}"
    names = expected(lead)
    if not all((folder / f"{n}.npz").is_file() for n in names):
        return False
    bands = []
    for n in names:
        with np.load(folder / f"{n}.npz") as z:
            bands.append(z["q"])
            wkt, tr = str(z["wkt"]), tuple(z["tr"])
    if len({b.shape for b in bands}) != 1:
        raise ValueError(f"{issue:%Y%m%dT%H}Z +{lead} h: fields have different grids")
    out = _hour_dir(raw_dir, issue) / f"{issue:%Y%m%dT%H}Z_{lead:03d}.tif"
    tmp = out.with_suffix(".tmp")
    with rasterio.open(tmp, "w", driver="GTiff", count=len(bands), height=bands[0].shape[0], width=bands[0].shape[1],
                       dtype="int16", nodata=NODATA, transform=rasterio.Affine(*tr), compress="zstd",
                       predictor=2, tiled=True) as dst:
        for i, (n, b) in enumerate(zip(names, bands), 1):
            dst.write(b, i)
            dst.set_band_description(i, n)
        dst.scales = tuple(1 / scale(n) for n in names)
        # GeoTIFF has no code for the model's rotated-pole projection, so it is kept as text.
        dst.update_tags(crs_wkt=wkt, method_version=METHOD_VERSION, issue_time_utc=_stamp(issue), lead_hour=lead,
                        source="Environment and Climate Change Canada, HRDPS")
    tmp.replace(out)
    with conn:
        conn.execute(
            """INSERT INTO hrdps_grids (issue_time_utc, lead_hour, valid_time_utc, raw_path, n_fields, size_bytes,
                                        stored_utc, method_version) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(issue_time_utc, lead_hour) DO UPDATE SET raw_path=excluded.raw_path, n_fields=excluded.n_fields,
                   size_bytes=excluded.size_bytes, stored_utc=excluded.stored_utc, method_version=excluded.method_version""",
            (_stamp(issue), lead, _stamp(issue + timedelta(hours=lead)), out.as_posix(), len(names), out.stat().st_size,
             _stamp(now), METHOD_VERSION))
    for n in names:  # our own temporary parts, now inside the GeoTIFF
        (folder / f"{n}.npz").unlink()
    try:
        folder.rmdir()
    except OSError:
        pass
    return True


class Mailbox:
    """ECCC's announcement queue. ``name_file`` keeps the queue's name, so the same box is used every time."""

    def __init__(self, name_file: Path):
        import ssl

        import pika

        name_file.parent.mkdir(parents=True, exist_ok=True)
        if not name_file.is_file():
            name_file.write_text(f"q_anonymous_mountain_{uuid.uuid4().hex}", encoding="ascii")
        self.queue = name_file.read_text(encoding="ascii").strip()
        self.conn = pika.BlockingConnection(pika.ConnectionParameters(
            BROKER, 5671, "/", pika.PlainCredentials("anonymous", "anonymous"),
            ssl_options=pika.SSLOptions(ssl.create_default_context(), BROKER),
            socket_timeout=20, blocked_connection_timeout=60, heartbeat=120))
        self.ch = self.conn.channel()
        self.ch.queue_declare(self.queue, durable=True, arguments={"x-expires": QUEUE_KEEP_H * 3600 * 1000})
        self.ch.queue_bind(self.queue, EXCHANGE, BINDING)

    def take(self, n: int) -> list[tuple[int, bytes]]:
        out = []
        while len(out) < n:
            method, _, body = self.ch.basic_get(self.queue, auto_ack=False)
            if method is None:
                break
            out.append((method.delivery_tag, body))
        return out

    def done(self, tag: int) -> None:
        self.ch.basic_ack(tag)

    def wait(self, seconds: float) -> None:
        self.conn.sleep(seconds)  # also answers the server's heartbeats

    def close(self) -> None:
        self.conn.close()


def _known(conn: sqlite3.Connection) -> set[tuple[str, int]]:
    return {(r[0], r[1]) for r in conn.execute("SELECT issue_time_utc, lead_hour FROM hrdps_grids")}


def _fetch_all(conn, posts: list[tuple[int | None, Post]], raw_dir, get, report, now, mailbox=None) -> None:
    done_hours = _known(conn)
    asked: set[tuple] = set()  # the same file can be announced twice
    with ThreadPoolExecutor(CONNECTIONS) as pool:
        futures = {}
        for tag, p in posts:
            key = (p.issue, p.lead, p.field)
            if (_stamp(p.issue), p.lead) in done_hours or key in asked:
                if mailbox is not None:
                    mailbox.done(tag)
                continue
            asked.add(key)
            futures[pool.submit(store_part, p, raw_dir, get)] = (tag, p)
        pending = set(futures)
        while pending:
            ready = {f for f in pending if f.done()}
            for f in ready:
                tag, p = futures[f]
                try:
                    size = f.result()
                    report.requests += size > 0
                    report.megabytes += size / 1e6
                    if finish_hour(conn, p.issue, p.lead, raw_dir, now):
                        report.rows_written += 1
                        done_hours.add((_stamp(p.issue), p.lead))
                except Exception as exc:  # one missing file never stops the others
                    report.errors.append(f"{p.issue:%Y%m%dT%H}Z +{p.lead} h {p.field}: {exc}")
                if mailbox is not None:
                    mailbox.done(tag)
            pending -= ready
            if pending:
                mailbox.wait(0.2) if mailbox is not None else time.sleep(0.05)


def check_space(raw_dir: Path, min_free_gb: float = MIN_FREE_GB) -> None:
    import shutil

    raw_dir.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(raw_dir).free / 1e9
    if free < min_free_gb:
        raise OSError(f"only {free:.0f} GB free where {raw_dir.as_posix()} lives; no new grids below {min_free_gb} GB")


def collect(conn: sqlite3.Connection, *, raw_dir: Path = RAW_DIR, mailbox=None, get: Callable[[str], bytes] = download,
            report: Report | None = None, max_minutes: float = 45, batch: int = 200,
            clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> Report:
    """Empty the mailbox once (or until ``max_minutes``)."""
    report = report or Report()
    check_space(raw_dir)
    box = mailbox or Mailbox(raw_dir / "queue_name.txt")
    end = clock() + timedelta(minutes=max_minutes)
    seen = 0
    try:
        while clock() < end:
            cards = box.take(batch)
            if not cards:
                break
            seen += len(cards)
            wanted = []
            for tag, body in cards:
                post = parse_message(body)
                if post is None:
                    box.done(tag)
                else:
                    wanted.append((tag, post))
            _fetch_all(conn, wanted, raw_dir, get, report, clock(), box)
    finally:
        box.close()
    report.notes.append(f"{seen} announcements, {report.requests} files, {report.megabytes:.0f} MB downloaded")
    return report


def fetch_run(conn: sqlite3.Connection, issue: datetime, leads: Iterable[int], *, raw_dir: Path = RAW_DIR,
              get: Callable[[str], bytes] = download, report: Report | None = None,
              now: datetime | None = None) -> Report:
    """One run by address, for a test or a gap."""
    report = report or Report()
    check_space(raw_dir)
    _fetch_all(conn, [(None, p) for p in direct_posts(issue, leads)], raw_dir, get, report, now or datetime.now(UTC))
    return report


def read_hour(path: Path | str) -> tuple[dict[str, np.ndarray], object, object]:
    """Fields of one stored hour as real numbers (NaN where missing), with CRS and transform."""
    import rasterio
    import rasterio.crs

    with rasterio.open(path) as src:
        raw = src.read()
        out = {}
        for name, band in zip(src.descriptions, raw):
            out[name] = np.where(band == NODATA, np.nan, band / scale(name)).astype("float32")
        return out, rasterio.crs.CRS.from_wkt(src.tags()["crs_wkt"]), src.transform


def wind_at_height(fields: dict[str, np.ndarray], height_m: np.ndarray | float) -> tuple[np.ndarray, np.ndarray]:
    """Speed (m/s) and direction (degrees from, as the file gives it) at a height above sea level, cell by cell.

    Between the two pressure levels around the height, through the east and north parts, so 350 and
    10 degrees average to 0 and not 180. NaN outside the stored levels: nothing is extrapolated.
    """
    z = np.stack([fields[f"HGT_ISBL_{p:04d}"] for p in LEVELS])
    s = np.stack([fields[f"WIND_ISBL_{p:04d}"] for p in LEVELS])
    d = np.radians(np.stack([fields[f"WDIR_ISBL_{p:04d}"] for p in LEVELS]))
    u, v = s * np.sin(d), s * np.cos(d)
    h = np.broadcast_to(np.asarray(height_m, dtype="float32"), z.shape[1:])
    i = np.sum(z <= h, axis=0) - 1
    ok = (i >= 0) & (i < len(LEVELS) - 1)
    i = np.clip(i, 0, len(LEVELS) - 2)[None]
    z0, z1 = np.take_along_axis(z, i, 0)[0], np.take_along_axis(z, i + 1, 0)[0]
    with np.errstate(invalid="ignore", divide="ignore"):  # NaN where a level is missing
        w = (h - z0) / (z1 - z0)
        mix = [np.take_along_axis(a, i, 0)[0] * (1 - w) + np.take_along_axis(a, i + 1, 0)[0] * w for a in (u, v)]
    speed = np.where(ok, np.hypot(*mix), np.nan)
    return speed, np.where(ok, np.degrees(np.arctan2(mix[0], mix[1])) % 360, np.nan)


def cell_index(crs, transform, shape: tuple[int, int], lons, lats) -> tuple[np.ndarray, np.ndarray]:
    """Row and column of the grid cell holding each point; -1 for points outside the stored window."""
    from rasterio.warp import transform as project

    xs, ys = project("EPSG:4326", crs, list(lons), list(lats))
    inv = ~transform
    cols, rows = inv @ (np.asarray(xs, dtype="float64"), np.asarray(ys, dtype="float64"))
    rows, cols = np.floor(rows).astype(int), np.floor(cols).astype(int)
    inside = (rows >= 0) & (rows < shape[0]) & (cols >= 0) & (cols < shape[1])
    return np.where(inside, rows, -1), np.where(inside, cols, -1)


def newest_hours(conn: sqlite3.Connection) -> list[dict]:
    """Stored hours of the newest run that has at least 12 of them."""
    row = conn.execute("""SELECT issue_time_utc FROM hrdps_grids GROUP BY issue_time_utc HAVING COUNT(*) >= 12
                          ORDER BY issue_time_utc DESC LIMIT 1""").fetchone()
    if row is None:
        return []
    return [dict(r) for r in conn.execute(
        "SELECT * FROM hrdps_grids WHERE issue_time_utc = ? ORDER BY lead_hour", (row[0],))]


def summary(conn: sqlite3.Connection) -> str:
    n, runs, size, first, last = conn.execute(
        """SELECT COUNT(*), COUNT(DISTINCT issue_time_utc), COALESCE(SUM(size_bytes), 0), MIN(issue_time_utc),
                  MAX(issue_time_utc) FROM hrdps_grids""").fetchone()
    return json.dumps({"hours": n, "runs": runs, "gigabytes": round(size / 1e9, 2), "first_run": first, "newest_run": last})
