"""Mountain Conditions Report adapter (P6-01, D78).

mountainconditions.ca shows its newest reports (about 9) on ``/reports/list``; each report page
has the title, type, location line, guide, date, text and one map point. There is no paging, so
a regular crawl keeps up from the list, and ``history`` walks older report ids (``/node/<id>``)
a few at a time, newest first, at the robots.txt delay of 10 s.

Stored: link, metadata and rule facts with short quotes (``web_reports``, ``web_facts``). The page
itself goes only to git-ignored ``data/raw/web/web_mcr/``.
"""

from __future__ import annotations

import html as htmlmod
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from . import facts as fx
from . import store as st
from .polite import Disallowed, PoliteFetcher
from .store import CrawlReport

SOURCE_ID = "web_mcr"
BASE = "https://mountainconditions.ca"
LIST_URL = BASE + "/reports/list"
PARSER_VERSION = "mcr-parser-v1"
MONTHS = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}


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


def _text(fragment: str) -> str:
    fragment = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", fragment)
    fragment = re.sub(r"(?i)</p>|<br\s*/?>", "\n", fragment)
    return re.sub(r"[ \t]+", " ", htmlmod.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def parse_date(s: str) -> str | None:
    m = re.search(r"\b([A-Z][a-z]{2}) (\d{1,2}), (\d{4})\b", s or "")
    if not m or m.group(1) not in MONTHS:
        return None
    return f"{m.group(3)}-{MONTHS[m.group(1)]:02d}-{int(m.group(2)):02d}"


def parse_list(page: str) -> list[ListEntry]:
    out, seen = [], set()
    for m in re.finditer(r'data-nid="(\d+)"[^>]*onClick=window\.location=\'(/reports/[^\']+)\'', page):
        nid, path = m.group(1), m.group(2)
        if nid in seen:
            continue
        seen.add(nid)
        t = re.search(r'<h2\s*>\s*<a href="' + re.escape(path) + r'">([^<]*)</a>', page[m.end():m.end() + 4000])
        out.append(ListEntry(nid, BASE + path, htmlmod.unescape(t.group(1)).strip() if t else ""))
    return out


def _one(pattern: str, page: str) -> str:
    m = re.search(pattern, page, re.S)
    return _text(m.group(1)) if m else ""


def parse_report(page: str, url: str) -> Report:
    nid = _one(r'class="node node-reports[^"]*"\s+data-nid="(\d+)"', page)
    if not nid:
        raise ValueError(f"{url}: not a report page (no report node)")
    body = re.search(r'<div class="field field-name-body.*?property="content:encoded">(.*?)</div></div></div>', page, re.S)
    canon = re.search(r'<link rel="canonical" href="([^"]+)"', page)
    if canon and canon.group(1).startswith(BASE + "/reports/"):
        url = canon.group(1)
    point = re.search(r'"lat":(-?[\d.]+),"lon":(-?[\d.]+),"feature_id":"' + nid + '"', page)
    author = _one(r'<div class="submitted--author">(.*?)<div class="submitted--assoc">', page) or \
        _one(r'<div class="submitted--author">(.*?)</div>', page)
    return Report(
        nid=nid, url=url, title=_one(r'<h2\s*>(.*?)</h2>', page.split('class="node node-reports', 1)[1]),
        kind=_one(r'<h3 class="report--type">(.*?)</h3>', page), location=_one(r'<h4 class="report--location">(.*?)</h4>', page),
        author=author, published_date=parse_date(_one(r'<p class="submitted--date">(.*?)</p>', page)),
        lat=float(point.group(1)) if point else None, lon=float(point.group(2)) if point else None,
        text=_text(body.group(1)) if body else "",
    )


def _fetch(conn, fetcher: PoliteFetcher, url: str, raw_dir: Path, name: str,
           clock=lambda: datetime.now(UTC)) -> tuple[int | None, str]:
    return st.fetch_logged(conn, fetcher, SOURCE_ID, url, raw_dir, name, clock)


def store(conn: sqlite3.Connection, rep: Report, refs: list[fx.PeakRef], now: datetime) -> int:
    """Write one report and its facts. Returns the number of facts. MCR's date is the post date."""
    meta = st.ReportMeta(url=rep.url, key=rep.nid, title=rep.title, kind=rep.kind, location=rep.location,
                         author=rep.author, published_date=rep.published_date, observed_date=None,
                         lat=rep.lat, lon=rep.lon, text=rep.text)
    return st.store_report(conn, SOURCE_ID, PARSER_VERSION, meta, refs, now)


def reparse(conn: sqlite3.Connection, raw_dir: Path) -> CrawlReport:
    """Facts again from the cached pages (after a rule change); no request is made."""
    def rebuild(page: str, row) -> st.ReportMeta:
        r = parse_report(page, row["url"])
        return st.ReportMeta(url=row["url"], key=r.nid, title=r.title, kind=r.kind, location=r.location,
                             author=r.author, published_date=r.published_date, observed_date=None,
                             lat=r.lat, lon=r.lon, text=r.text)
    return st.reparse(conn, SOURCE_ID, raw_dir, rebuild)


def known_ids(conn: sqlite3.Connection) -> set[str]:
    return st.known_keys(conn, SOURCE_ID)


def crawl(conn: sqlite3.Connection, fetcher: PoliteFetcher, raw_dir: Path, now: datetime | None = None,
          history: int = 0, report: CrawlReport | None = None) -> CrawlReport:
    """New reports from the list, then up to ``history`` older report ids not yet stored."""
    now = now or datetime.now(UTC)
    rep_out = report if report is not None else CrawlReport()
    refs = fx.peak_refs(conn)
    known = known_ids(conn)
    raw_dir = raw_dir / SOURCE_ID
    with conn:
        status, page = _fetch(conn, fetcher, LIST_URL, raw_dir, f"list-{now:%Y%m%dT%H%M}")
    rep_out.pages += 1
    if status != 200:
        rep_out.errors.append(f"report list: HTTP {status}")
        return rep_out
    entries = parse_list(page)
    if not entries:
        rep_out.errors.append("report list: no reports found (page layout changed?)")
        return rep_out
    todo = [(e.nid, e.url) for e in entries if e.nid not in known]
    if history > 0:
        lowest = min([int(e.nid) for e in entries] + [int(k) for k in known if k.isdigit()])
        older = [str(n) for n in range(lowest - 1, 0, -1) if str(n) not in known][:history]
        todo += [(n, f"{BASE}/node/{n}") for n in older]
    for nid, url in todo:
        try:
            with conn:
                status, page = _fetch(conn, fetcher, url, raw_dir, nid)
                rep_out.pages += 1
                if status in (403, 404, 410):
                    continue  # deleted, unpublished or not a report
                if status != 200:
                    rep_out.errors.append(f"{url}: HTTP {status}")
                    continue
                try:
                    r = parse_report(page, url)
                except ValueError:
                    continue  # a node id that is not a report (a page, a guide profile)
                if r.nid != nid:
                    continue
                n = store(conn, r, refs, now)
                rep_out.reports_new += 1
                rep_out.facts += n
                rep_out.rows_written += 1 + n
        except Disallowed as e:
            rep_out.errors.append(str(e))
            break
        except Exception as e:  # noqa: BLE001 - one bad page never stops the crawl
            rep_out.errors.append(f"{url}: {type(e).__name__}: {e}")
    rep_out.notes.append(f"{rep_out.reports_new} new reports, {rep_out.facts} facts, {rep_out.pages} pages, "
                         f"{fetcher.requests} requests")
    return rep_out
