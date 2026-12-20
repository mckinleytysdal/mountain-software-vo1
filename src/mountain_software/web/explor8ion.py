"""Explor8ion adapter (P6-02, D80): Vern Dewit's trip reports at explor8ion.com.

The site's robots.txt allows every path but ``/search/`` and sets ``Content-Signal:
search=yes, ai-train=no, use=reference``. So this adapter does what a search index does: it keeps
the link, the trip date, the place, the activity and the facts the P3-02 phrase rules find, each
with a quote of at most 200 characters. The text is never stored and never sent to a language
model (``ai_extraction = false`` in the registry).

``/trips/`` lists every trip (about 930) by year, each with its date and place, so one request
tells us what is new. A regular crawl reads trips dated within ``RECENT_DAYS`` that are not yet
stored; ``history`` reads that many older ones, newest first, at the 10 s pace.

A trip's date is the day it was climbed (``observed_date``); the site shows no post date. The map
point is the centre of the author's GPS track link (a Gaia GPS map view), which is near the route,
not the summit, so a peak named in the title wins over the nearest-summit match.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from . import facts as fx
from . import store as st
from .polite import Disallowed, PoliteFetcher
from .store import CrawlReport

SOURCE_ID = "web_explor8ion"
BASE = "https://explor8ion.com"
LIST_URL = BASE + "/trips/"
PARSER_VERSION = "explor8ion-parser-v1"
AUTHOR = "Vern Dewit"
RECENT_DAYS = 60
MONTHS = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
LONG_MONTHS = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                            "September", "October", "November", "December"], 1)}


@dataclass
class TripEntry:
    slug: str
    url: str
    title: str
    observed_date: str | None
    place: str


@dataclass
class Trip:
    slug: str
    url: str
    title: str
    observed_date: str | None
    place: str
    activity: str
    lat: float | None
    lon: float | None
    text: str


def _short_date(year: int, where: str) -> tuple[str | None, str]:
    """'Oct 31, Rundle Peaks, Kananaskis Country' in the 2026 section -> ('2026-10-31', 'Rundle Peaks, ...')."""
    m = re.match(r"^([A-Z][a-z]{2}) (\d{1,2})\b[^,]*,\s*(.*)$", where)
    if not m or m.group(1) not in MONTHS:
        return None, where
    try:
        return date(year, MONTHS[m.group(1)], int(m.group(2))).isoformat(), m.group(3).strip()
    except ValueError:
        return None, m.group(3).strip()


def parse_list(page: str) -> list[TripEntry]:
    """Every trip on /trips/, in page order (newest first)."""
    out: list[TripEntry] = []
    seen: set[str] = set()
    sections = re.split(r'<h2 id="y(\d{4})"', page)
    for i in range(1, len(sections) - 1, 2):
        year, body = int(sections[i]), sections[i + 1]
        for item in re.finditer(r'<a class="title" href="/trips/([^"/]+)/">(.*?)</a>\s*<p class="where">(.*?)</p>', body, re.S):
            slug = item.group(1)
            if slug in seen:
                continue
            seen.add(slug)
            when, place = _short_date(year, st.html_text(item.group(3)))
            out.append(TripEntry(slug, f"{BASE}/trips/{slug}/", st.html_text(item.group(2)), when, place))
    return out


def _meta(page: str, key: str) -> str:
    m = re.search(r'data-pagefind-meta="' + key + r':([^"]*)"', page)
    return st.html_text(m.group(1)) if m else ""


def _long_date(s: str) -> str | None:
    m = re.search(r"\b([A-Z][a-z]+) (\d{1,2}),? (\d{4})\b", s or "")
    if not m or m.group(1) not in LONG_MONTHS:
        return None
    try:
        return date(int(m.group(3)), LONG_MONTHS[m.group(1)], int(m.group(2))).isoformat()
    except ValueError:
        return None


def parse_trip(page: str, url: str) -> Trip:
    art = re.search(r"<article data-pagefind-body>(.*?)</article>", page, re.S)
    h1 = re.search(r"<h1>(.*?)</h1>", page, re.S)
    if not art or not h1:
        raise ValueError(f"{url}: not a trip page (no article or title)")
    slug = re.search(r"/trips/([^/]+)/?$", url)
    prose = re.search(r'<div class="prose">(.*)', art.group(1), re.S)
    gaia = re.search(r'gaiagps\.com/map/\?loc=[\d.]+/(-?[\d.]+)/(-?[\d.]+)', art.group(1))
    lat = lon = None
    if gaia:
        lon, lat = float(gaia.group(1)), float(gaia.group(2))
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            lat = lon = None
    return Trip(
        slug=slug.group(1) if slug else url, url=url, title=st.html_text(h1.group(1)),
        observed_date=_long_date(_meta(page, "when")), place=_meta(page, "place"), activity=_meta(page, "activity"),
        lat=lat, lon=lon, text=st.html_text(prose.group(1)) if prose else "",
    )


def store(conn: sqlite3.Connection, trip: Trip, refs: list[fx.PeakRef], now: datetime) -> int:
    meta = st.ReportMeta(url=trip.url, key=trip.slug, title=trip.title, kind=trip.activity, location=trip.place,
                         author=AUTHOR, published_date=None, observed_date=trip.observed_date,
                         lat=trip.lat, lon=trip.lon, text=trip.text)
    return st.store_report(conn, SOURCE_ID, PARSER_VERSION, meta, refs, now)


def reparse(conn: sqlite3.Connection, raw_dir: Path) -> CrawlReport:
    """Facts again from the cached pages (after a rule change); no request is made."""
    def rebuild(page: str, row) -> st.ReportMeta:
        t = parse_trip(page, row["url"])
        return st.ReportMeta(url=row["url"], key=row["report_key"], title=t.title, kind=t.activity,
                             location=t.place or row["location_text"], author=AUTHOR, published_date=None,
                             observed_date=t.observed_date or row["observed_date"], lat=t.lat, lon=t.lon, text=t.text)
    return st.reparse(conn, SOURCE_ID, raw_dir, rebuild)


def crawl(conn: sqlite3.Connection, fetcher: PoliteFetcher, raw_dir: Path, now: datetime | None = None,
          history: int = 0, report: CrawlReport | None = None, recent_days: int = RECENT_DAYS) -> CrawlReport:
    """Trips from the last ``recent_days`` not yet stored, then up to ``history`` older ones."""
    now = now or datetime.now(UTC)
    rep_out = report if report is not None else CrawlReport()
    refs = fx.peak_refs(conn)
    known = st.known_keys(conn, SOURCE_ID)
    raw_dir = raw_dir / SOURCE_ID
    with conn:
        status, page = st.fetch_logged(conn, fetcher, SOURCE_ID, LIST_URL, raw_dir, f"list-{now:%Y%m%dT%H%M}")
    rep_out.pages += 1
    if status != 200:
        rep_out.errors.append(f"trip list: HTTP {status}")
        return rep_out
    entries = parse_list(page)
    if not entries:
        rep_out.errors.append("trip list: no trips found (page layout changed?)")
        return rep_out
    cutoff = (now - timedelta(days=recent_days)).date().isoformat()
    unseen = [e for e in entries if e.slug not in known]
    recent = [e for e in unseen if e.observed_date and e.observed_date >= cutoff]
    picked = {e.slug for e in recent}
    older = [e for e in unseen if e.slug not in picked][:max(0, history)]
    for e in recent + older:
        try:
            with conn:
                status, page = st.fetch_logged(conn, fetcher, SOURCE_ID, e.url, raw_dir, e.slug)
                rep_out.pages += 1
                if status in (403, 404, 410):
                    continue
                if status != 200:
                    rep_out.errors.append(f"{e.url}: HTTP {status}")
                    continue
                trip = parse_trip(page, e.url)
                if trip.observed_date is None:
                    trip.observed_date = e.observed_date
                if not trip.place:
                    trip.place = e.place
                n = store(conn, trip, refs, now)
                rep_out.reports_new += 1
                rep_out.facts += n
                rep_out.rows_written += 1 + n
        except Disallowed as exc:
            rep_out.errors.append(str(exc))
            break
        except Exception as exc:  # noqa: BLE001 - one bad page never stops the crawl
            rep_out.errors.append(f"{e.url}: {type(exc).__name__}: {exc}")
    left = len(unseen) - len(recent) - len(older)
    rep_out.notes.append(f"{rep_out.reports_new} new trips, {rep_out.facts} facts, {rep_out.pages} pages, "
                         f"{fetcher.requests} requests; {left} older trips not read yet (use --history N)")
    return rep_out
