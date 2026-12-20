"""What every web adapter shares (P6-01, P6-02): the logged fetch and the report writer.

A fetch is always one row in ``web_fetches`` (refusals too) and, when it succeeds, one raw page
under the git-ignored raw folder. A report is one row in ``web_reports`` (link and metadata,
never the text) and its rule facts in ``web_facts``, replaced on every rerun.
"""

from __future__ import annotations

import hashlib
import html as htmlmod
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from . import facts as fx
from .polite import Disallowed, PoliteFetcher


@dataclass
class CrawlReport:
    rows_written: int = 0
    reports_new: int = 0
    facts: int = 0
    pages: int = 0
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class ReportMeta:
    """What a source tells us about one report. ``text`` is used for facts and then dropped."""

    url: str
    key: str
    title: str
    kind: str
    location: str
    author: str
    published_date: str | None
    observed_date: str | None
    lat: float | None
    lon: float | None
    text: str


def html_text(fragment: str) -> str:
    fragment = re.sub(r"(?is)<(script|style|iframe)[^>]*>.*?</\1>", " ", fragment)
    fragment = re.sub(r"(?i)</p>|<br\s*/?>", "\n", fragment)
    return re.sub(r"[ \t]+", " ", htmlmod.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def stamp(now: datetime) -> str:
    return now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_logged(conn: sqlite3.Connection, fetcher: PoliteFetcher, source_id: str, url: str, raw_dir: Path,
                 name: str, clock=lambda: datetime.now(UTC)) -> tuple[int | None, str]:
    """One logged request; the row gets the time the request finished, not the crawl's start."""
    try:
        status, body = fetcher.get(url)
    except Disallowed as e:
        conn.execute("INSERT INTO web_fetches (source_id, url, fetched_utc, note) VALUES (?, ?, ?, ?)",
                     (source_id, url, stamp(clock()), str(e)))
        raise
    raw_path = None
    if status == 200:
        raw_dir.mkdir(parents=True, exist_ok=True)
        raw = raw_dir / f"{name}.html"
        raw.write_bytes(body)
        raw_path = str(raw)
    conn.execute("INSERT INTO web_fetches (source_id, url, fetched_utc, http_status, sha256, raw_path) VALUES (?, ?, ?, ?, ?, ?)",
                 (source_id, url, stamp(clock()), status, hashlib.sha256(body).hexdigest(), raw_path))
    return status, body.decode("utf-8", "replace")


def store_report(conn: sqlite3.Connection, source_id: str, parser_version: str, rep: ReportMeta,
                 refs: list[fx.PeakRef], now: datetime) -> int:
    """Write one report and its facts. Returns the number of facts."""
    conn.execute(
        """INSERT INTO web_reports (url, source_id, report_key, title, kind, location_text, author, published_date,
               observed_date, lat, lon, fetched_utc, parser_version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(url) DO UPDATE SET title = excluded.title, kind = excluded.kind,
               location_text = excluded.location_text, author = excluded.author,
               published_date = excluded.published_date, observed_date = excluded.observed_date,
               lat = excluded.lat, lon = excluded.lon,
               fetched_utc = excluded.fetched_utc, parser_version = excluded.parser_version""",
        (rep.url, source_id, rep.key, rep.title, rep.kind, rep.location, rep.author, rep.published_date,
         rep.observed_date, rep.lat, rep.lon, stamp(now), parser_version),
    )
    conn.execute("DELETE FROM web_facts WHERE url = ?", (rep.url,))
    found = fx.extract(refs, rep.text, rep.title, rep.location, rep.lat, rep.lon)
    conn.executemany(
        """INSERT INTO web_facts (url, rule_id, rule_version, label, quote, peak_id, peak_how, peak_distance_m, method_version)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [(rep.url, f.rule_id, f.rule_version, f.label, f.quote, f.peak_id, f.peak_how, f.peak_distance_m,
          fx.METHOD_VERSION) for f in found],
    )
    return len(found)


def known_keys(conn: sqlite3.Connection, source_id: str) -> set[str]:
    return {r[0] for r in conn.execute("SELECT report_key FROM web_reports WHERE source_id = ?", (source_id,))}


def reparse(conn: sqlite3.Connection, source_id: str, raw_dir: Path, rebuild) -> CrawlReport:
    """Re-extract every stored report of a source from its cached raw page, with no request.

    ``rebuild(page, row)`` returns a :class:`ReportMeta` for one report (``row`` is its
    ``web_reports`` row) or raises ``ValueError``. Used after a rule or parser change.
    """
    out = CrawlReport()
    refs = fx.peak_refs(conn)
    rows = conn.execute("SELECT * FROM web_reports WHERE source_id = ? ORDER BY url", (source_id,)).fetchall()
    missing = 0
    for row in rows:
        raw = raw_dir / source_id / f"{row['report_key']}.html"
        if not raw.exists():
            missing += 1
            continue
        try:
            meta = rebuild(raw.read_bytes().decode("utf-8", "replace"), row)
        except ValueError as e:
            out.errors.append(f"{row['url']}: {e}")
            continue
        parser = conn.execute("SELECT parser_version FROM web_reports WHERE url = ?", (row["url"],)).fetchone()[0]
        fetched = datetime.fromisoformat(row["fetched_utc"].replace("Z", "+00:00"))
        with conn:
            n = store_report(conn, source_id, parser, meta, refs, fetched)
        out.reports_new += 1
        out.facts += n
    out.notes.append(f"{source_id}: {out.reports_new} reports re-read from raw pages, {out.facts} facts"
                     + (f"; {missing} without a raw page (not changed)" if missing else ""))
    return out
