"""Mountain Conditions Report adapter (P6-01, D78).

mountainconditions.ca shows its newest reports (about 9) on ``/reports/list``; each report page
has the title, type, location line, guide, date, text and one map point. There is no paging, so
a regular crawl keeps up from the list, and ``history`` walks older report ids (``/node/<id>``)
a few at a time, newest first, at the robots.txt delay of 10 s.

Stored: link, metadata and rule facts with short quotes (``web_reports``, ``web_facts``). The page
itself goes only to git-ignored ``data/raw/web/web_mcr/``.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from . import store as st
from .crawl import PageToRead, fetch_list, read_reports
from .page import SHORT_MONTHS, html_text, iso_date, map_point
from .polite import PoliteFetcher
from .store import CrawlReport, ReportMeta

SOURCE_ID = "web_mcr"
BASE = "https://mountainconditions.ca"
LIST_URL = BASE + "/reports/list"
PARSER_VERSION = "mcr-parser-v1"


@dataclass
class ListEntry:
    nid: str
    url: str
    title: str


@dataclass
class Report:
    nid: str
    url: str
    title: str
    kind: str
    location: str
    author: str
    published_date: str | None
    lat: float | None
    lon: float | None
    text: str


def parse_date(s: str | None) -> str | None:
    """'Dec 15, 2026' -> '2026-12-15'; None when there is no date or no such day."""
    m = re.search(r"\b([A-Z][a-z]{2}) (\d{1,2}), (\d{4})\b", s or "")
    return iso_date(m.group(3), SHORT_MONTHS.get(m.group(1)), m.group(2)) if m else None


def parse_list(page: str) -> list[ListEntry]:
    """The reports on the list page, in page order (newest first), each once."""
    out, seen = [], set()
    for m in re.finditer(r'data-nid="(\d+)"[^>]*onClick=window\.location=\'(/reports/[^\']+)\'', page):
        nid, path = m.group(1), m.group(2)
        if nid in seen:
            continue
        seen.add(nid)
        t = re.search(r'<h2\s*>\s*<a href="' + re.escape(path) + r'">([^<]*)</a>', page[m.end():m.end() + 4000])
        out.append(ListEntry(nid, BASE + path, html_text(t.group(1)) if t else ""))
    return out


def _one(pattern: str, page: str) -> str:
    """The text of the first match, or '' when the page has no such part."""
    m = re.search(pattern, page, re.S)
    return html_text(m.group(1)) if m else ""


def parse_report(page: str, url: str) -> Report:
    """One report page. Only the report node is required; any other part may be missing."""
    nid = _one(r'class="node node-reports[^"]*"\s+data-nid="(\d+)"', page)
    if not nid:
        raise ValueError(f"{url}: not a report page (no report node)")
    article = page.split('class="node node-reports', 1)[1]  # the page's own heading comes before it
    body = re.search(r'<div class="field field-name-body.*?property="content:encoded">(.*?)</div></div></div>', page, re.S)
    canonical = re.search(r'<link rel="canonical" href="([^"]+)"', page)
    if canonical and canonical.group(1).startswith(BASE + "/reports/"):
        url = canonical.group(1)
    point = re.search(r'"lat":(-?[\d.]+),"lon":(-?[\d.]+),"feature_id":"' + nid + '"', page)
    lat, lon = map_point(point.group(1), point.group(2)) if point else (None, None)
    # The author's name is followed by an association badge on some pages and not on others.
    author = (_one(r'<div class="submitted--author">(.*?)<div class="submitted--assoc">', page)
              or _one(r'<div class="submitted--author">(.*?)</div>', page))
    return Report(
        nid=nid,
        url=url,
        title=_one(r"<h2\s*>(.*?)</h2>", article),
        kind=_one(r'<h3 class="report--type">(.*?)</h3>', page),
        location=_one(r'<h4 class="report--location">(.*?)</h4>', page),
        author=author,
        published_date=parse_date(_one(r'<p class="submitted--date">(.*?)</p>', page)),
        lat=lat,
        lon=lon,
        text=html_text(body.group(1)) if body else "",
    )


def _meta(r: Report, url: str | None = None) -> ReportMeta:
    """What we store of a report. MCR shows the day it was posted, not the day of the trip."""
    return ReportMeta(url=url or r.url, key=r.nid, title=r.title, kind=r.kind, location=r.location, author=r.author,
                      published_date=r.published_date, observed_date=None, lat=r.lat, lon=r.lon, text=r.text)


def _parse_page(page: str, wanted: PageToRead) -> ReportMeta:
    r = parse_report(page, wanted.url)
    if r.nid != wanted.key:
        raise ValueError(f"{wanted.url}: shows report {r.nid}, not {wanted.key}")
    return _meta(r)


def pages_to_read(entries: list[ListEntry], known: set[str], history: int = 0) -> list[PageToRead]:
    """Listed reports not stored yet, then ``history`` older ids below the lowest one seen so far."""
    pages = [PageToRead(e.nid, e.url) for e in entries if e.nid not in known]
    if history > 0:
        lowest = min([int(e.nid) for e in entries] + [int(k) for k in known if k.isdigit()])
        older = [str(n) for n in range(lowest - 1, 0, -1) if str(n) not in known][:history]
        pages += [PageToRead(n, f"{BASE}/node/{n}", listed=False) for n in older]
    return pages


def crawl(conn: sqlite3.Connection, fetcher: PoliteFetcher, raw_dir: Path, now: datetime | None = None,
          history: int = 0, report: CrawlReport | None = None) -> CrawlReport:
    """New reports from the list, then up to ``history`` older report ids not yet stored."""
    now = now or datetime.now(UTC)
    report = report if report is not None else CrawlReport()
    raw_dir = raw_dir / SOURCE_ID
    page = fetch_list(conn, fetcher, SOURCE_ID, LIST_URL, raw_dir, now, report, "report list")
    if page is None:
        return report
    entries = parse_list(page)
    if not entries:
        report.errors.append("report list: no reports found (page layout changed?)")
        return report
    pages = pages_to_read(entries, st.known_keys(conn, SOURCE_ID), history)
    read_reports(conn, fetcher, SOURCE_ID, PARSER_VERSION, pages, _parse_page, raw_dir, now, report)
    report.notes.append(f"{report.reports_new} new reports, {report.facts} facts, {report.pages} pages, "
                        f"{fetcher.requests} requests")
    return report


def reparse(conn: sqlite3.Connection, raw_dir: Path) -> CrawlReport:
    """Facts again from the cached pages (after a rule change); no request is made."""
    return st.reparse(conn, SOURCE_ID, raw_dir, lambda page, row: _meta(parse_report(page, row["url"]), row["url"]))
