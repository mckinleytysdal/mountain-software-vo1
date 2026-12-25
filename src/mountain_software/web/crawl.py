"""The crawl every website shares: read the list, then each new report page, one at a time.

    fetch (polite, logged) -> parse (the adapter's own) -> store (link and facts, never the text)

An adapter (``mcr``, ``explor8ion``) only says where the list is, which pages it wants and how to
read one. What happens when something goes wrong is decided here, once, for every site:

- The request log is saved on its own, before the page is read. So a refusal, a network failure
  or a page we could not understand still leaves its row in ``web_fetches``.
- One bad page is an error line in the report, and the next page is read.
- A robots.txt refusal ends the crawl of that site.
"""

from __future__ import annotations

import hashlib
import logging
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ..times import to_text
from . import facts as fx
from .polite import Disallowed, PoliteFetcher
from .store import CrawlReport, ReportMeta, store_report

log = logging.getLogger(__name__)

GONE = (403, 404, 410)  # deleted, unpublished or private: nothing to read, and not an error


@dataclass(frozen=True)
class PageToRead:
    key: str  # the site's own id for the report; also the raw file's name
    url: str
    # False for an address we guessed (an older id): it may well be something other than a report.
    listed: bool = True


# parse(page html, which page) -> the report, or ValueError when the page is not a report we can read.
Parse = Callable[[str, PageToRead], ReportMeta]


def fetch_logged(conn: sqlite3.Connection, fetcher: PoliteFetcher, source_id: str, url: str, raw_dir: Path,
                 name: str, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> tuple[int, str]:
    """One request and its row in ``web_fetches``, committed whatever the outcome.

    The row gets the time the request finished, not the crawl's start. Failures are logged and raised again.
    """
    def log_row(status: int | None = None, sha256: str | None = None, raw_path: str | None = None,
                note: str | None = None) -> None:
        with conn:
            conn.execute(
                """INSERT INTO web_fetches (source_id, url, fetched_utc, http_status, sha256, raw_path, note)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""", (source_id, url, to_text(clock()), status, sha256, raw_path, note))

    try:
        status, body = fetcher.get(url)
    except Disallowed as exc:
        log_row(note=str(exc))
        raise
    except Exception as exc:
        log_row(note=f"{type(exc).__name__}: {exc}")
        raise
    raw_path = None
    if status == 200:
        raw_dir.mkdir(parents=True, exist_ok=True)
        raw = raw_dir / f"{name}.html"
        raw.write_bytes(body)
        raw_path = str(raw)
    log_row(status, hashlib.sha256(body).hexdigest(), raw_path)
    return status, body.decode("utf-8", "replace")


def _problem(report: CrawlReport, text: str) -> None:
    log.warning(text)
    report.errors.append(text)


def fetch_list(conn: sqlite3.Connection, fetcher: PoliteFetcher, source_id: str, url: str, raw_dir: Path,
               now: datetime, report: CrawlReport, what: str) -> str | None:
    """The page that lists the reports, or None with the reason in ``report.errors``."""
    try:
        status, page = fetch_logged(conn, fetcher, source_id, url, raw_dir, f"list-{now:%Y%m%dT%H%M}")
    except Disallowed as exc:
        _problem(report, f"{what}: {exc}")
        return None
    except Exception as exc:  # noqa: BLE001 - the site is down: say so, the other sources go on
        _problem(report, f"{what}: {type(exc).__name__}: {exc}")
        return None
    report.pages += 1
    if status != 200:
        _problem(report, f"{what}: HTTP {status}")
        return None
    return page


def read_reports(conn: sqlite3.Connection, fetcher: PoliteFetcher, source_id: str, parser_version: str,
                 pages: Iterable[PageToRead], parse: Parse, raw_dir: Path, now: datetime, report: CrawlReport) -> None:
    """Fetch, parse and store each page. Results and problems go into ``report``."""
    refs = fx.peak_refs(conn)
    for page in pages:
        try:
            status, text = fetch_logged(conn, fetcher, source_id, page.url, raw_dir, page.key)
            report.pages += 1
            if status in GONE:
                continue
            if status != 200:
                _problem(report, f"{page.url}: HTTP {status}")
                continue
            try:
                meta = parse(text, page)
            except ValueError:
                if page.listed:
                    raise  # the site calls it a report but we cannot read it: its layout may have changed
                continue  # a guessed address that is a guide profile or some other page
            with conn:
                facts = store_report(conn, source_id, parser_version, meta, refs, now)
        except Disallowed as exc:
            _problem(report, str(exc))
            break
        except Exception as exc:  # noqa: BLE001 - one bad page never stops the crawl
            _problem(report, f"{page.url}: {type(exc).__name__}: {exc}")
        else:
            report.reports_new += 1
            report.facts += facts
            report.rows_written += 1 + facts
