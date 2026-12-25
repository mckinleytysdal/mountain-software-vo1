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
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import store as st
from .crawl import PageToRead, fetch_list, read_reports
from .page import MONTHS, SHORT_MONTHS, html_text, iso_date, map_point
from .polite import PoliteFetcher
from .store import CrawlReport, ReportMeta

SOURCE_ID = "web_explor8ion"
BASE = "https://explor8ion.com"
LIST_URL = BASE + "/trips/"
PARSER_VERSION = "explor8ion-parser-v1"
AUTHOR = "Vern Dewit"
RECENT_DAYS = 60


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
    if not m or m.group(1) not in SHORT_MONTHS:
        return None, where  # no date in front: the whole line is the place
    return iso_date(year, SHORT_MONTHS[m.group(1)], m.group(2)), m.group(3).strip()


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
            when, place = _short_date(year, html_text(item.group(3)))
            out.append(TripEntry(slug, f"{BASE}/trips/{slug}/", html_text(item.group(2)), when, place))
    return out


def _meta(page: str, key: str) -> str:
    m = re.search(r'data-pagefind-meta="' + key + r':([^"]*)"', page)
    return html_text(m.group(1)) if m else ""


def _long_date(s: str) -> str | None:
    """'December 2, 2026' -> '2026-12-02'; None when there is no date or no such day."""
    m = re.search(r"\b([A-Z][a-z]+) (\d{1,2}),? (\d{4})\b", s or "")
    return iso_date(m.group(3), MONTHS.get(m.group(1)), m.group(2)) if m else None


def parse_trip(page: str, url: str) -> Trip:
    """One trip page. The article and its title are required; any other part may be missing."""
    article = re.search(r"<article data-pagefind-body>(.*?)</article>", page, re.S)
    h1 = re.search(r"<h1>(.*?)</h1>", page, re.S)
    if not article or not h1:
        raise ValueError(f"{url}: not a trip page (no article or title)")
    slug = re.search(r"/trips/([^/]+)/?$", url)
    prose = re.search(r'<div class="prose">(.*)', article.group(1), re.S)
    gaia = re.search(r"gaiagps\.com/map/\?loc=[\d.]+/(-?[\d.]+)/(-?[\d.]+)", article.group(1))
    lat, lon = map_point(gaia.group(2), gaia.group(1)) if gaia else (None, None)  # Gaia writes lon/lat
    return Trip(
        slug=slug.group(1) if slug else url,
        url=url,
        title=html_text(h1.group(1)),
        observed_date=_long_date(_meta(page, "when")),
        place=_meta(page, "place"),
        activity=_meta(page, "activity"),
        lat=lat,
        lon=lon,
        text=html_text(prose.group(1)) if prose else "",
    )


def _report_meta(t: Trip, key: str, listed_date: str | None, listed_place: str) -> ReportMeta:
    """What we store of a trip. Where the page has no date or place, the list's values stand in."""
    return ReportMeta(url=t.url, key=key, title=t.title, kind=t.activity, location=t.place or listed_place, author=AUTHOR,
                      published_date=None, observed_date=t.observed_date or listed_date, lat=t.lat, lon=t.lon, text=t.text)


def trips_to_read(entries: list[TripEntry], known: set[str], cutoff: str, history: int = 0) -> tuple[list[TripEntry], int]:
    """Unread trips dated ``cutoff`` or later, then ``history`` older ones; and how many stay unread."""
    unseen = [e for e in entries if e.slug not in known]
    recent = [e for e in unseen if e.observed_date and e.observed_date >= cutoff]
    older = [e for e in unseen if e not in recent][:max(0, history)]
    return recent + older, len(unseen) - len(recent) - len(older)


def crawl(conn: sqlite3.Connection, fetcher: PoliteFetcher, raw_dir: Path, now: datetime | None = None,
          history: int = 0, report: CrawlReport | None = None, recent_days: int = RECENT_DAYS) -> CrawlReport:
    """Trips from the last ``recent_days`` not yet stored, then up to ``history`` older ones."""
    now = now or datetime.now(UTC)
    report = report if report is not None else CrawlReport()
    raw_dir = raw_dir / SOURCE_ID
    page = fetch_list(conn, fetcher, SOURCE_ID, LIST_URL, raw_dir, now, report, "trip list")
    if page is None:
        return report
    entries = parse_list(page)
    if not entries:
        report.errors.append("trip list: no trips found (page layout changed?)")
        return report
    cutoff = (now - timedelta(days=recent_days)).date().isoformat()
    trips, left = trips_to_read(entries, st.known_keys(conn, SOURCE_ID), cutoff, history)
    listed = {e.slug: e for e in trips}

    def parse(text: str, wanted: PageToRead) -> ReportMeta:
        entry = listed[wanted.key]
        return _report_meta(parse_trip(text, wanted.url), entry.slug, entry.observed_date, entry.place)

    pages = [PageToRead(e.slug, e.url) for e in trips]
    read_reports(conn, fetcher, SOURCE_ID, PARSER_VERSION, pages, parse, raw_dir, now, report)
    report.notes.append(f"{report.reports_new} new trips, {report.facts} facts, {report.pages} pages, "
                        f"{fetcher.requests} requests; {left} older trips not read yet (use --history N)")
    return report


def reparse(conn: sqlite3.Connection, raw_dir: Path) -> CrawlReport:
    """Facts again from the cached pages (after a rule change); no request is made."""
    return st.reparse(conn, SOURCE_ID, raw_dir, lambda page, row: _report_meta(
        parse_trip(page, row["url"]), row["report_key"], row["observed_date"], row["location_text"]))
