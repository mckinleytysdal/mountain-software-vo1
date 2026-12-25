"""Posts captured by hand (P6-05, D83): text McKinley pastes from a post he is reading.

D76 rules out agents that log into Facebook or Instagram. Instead, when McKinley reads a useful
post (a Facebook group, Instagram, a forum, an email), he pastes its text, with the link, author
and dates if he has them. This module:

1. writes the text to the git-ignored ``data/raw/captures/<sha256>.txt`` (private, never
   committed, never published);
2. stores the link, platform, author as shown, posted and trip dates, an optional peak and a
   note in ``captures``;
3. runs the P3-02 phrase rules on the text and stores each fact with a quote of at most 200
   characters and its peak (``capture_facts``): the peak McKinley picked, else one named in the
   quote, else none.

The same text twice is one capture (keyed by its SHA-256): a rerun updates it, without duplicates.
The local model reads these texts in P6-03; nothing here sends them anywhere.

The browser button (``extension/capture-button``, P6-17, D94) writes each post McKinley clicks on to
a small JSON file in his Downloads folder; :func:`import_inbox` stores those files the same way.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .web import facts as fx
from .web.registry import load_sources

METHOD_VERSION = "capture-v1"
DEFAULT_RAW_DIR = Path("data/raw/captures")
PLATFORMS = ("facebook", "instagram", "forum", "email", "website", "other")
MAX_CHARS = 50_000
INBOX = Path.home() / "Downloads" / "MountainCaptures"
INBOX_FORMAT = "mountain-capture-1"
MAX_FILE_BYTES = 400_000
SOCIAL = {"facebook.com": "facebook", "instagram.com": "instagram"}
KEEP_QUERY = {"story_fbid", "fbid", "id", "v", "multi_permalinks"}  # what names a Facebook post; the rest is tracking
TRACKING = ("utm_", "fbclid", "igsh", "__cft__", "__tn__")


class CaptureError(ValueError):
    """The capture is not stored: the reason is in the message."""


@dataclass(frozen=True)
class Saved:
    capture_id: int
    new: bool
    facts: list[fx.Fact]
    raw_path: Path


def _day(value: str | date | None, what: str) -> str | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value.isoformat()
    try:
        return date.fromisoformat(str(value).strip()).isoformat()
    except ValueError as e:
        raise CaptureError(f"{what} must be YYYY-MM-DD, not {value!r}") from e


def _facts(conn: sqlite3.Connection, text: str, peak_id: str | None) -> list[fx.Fact]:
    refs = fx.peak_refs(conn)
    out = []
    for f in fx.extract(refs, text):
        if peak_id and f.peak_how != "quote":
            f = fx.Fact(f.rule_id, f.rule_version, f.label, f.quote, peak_id, "given", None)
        out.append(f)
    return out


def add(conn: sqlite3.Connection, text: str, *, url: str | None = None, platform: str = "other",
        author: str | None = None, posted: str | date | None = None, observed: str | date | None = None,
        peak_id: str | None = None, note: str | None = None, raw_dir: Path = DEFAULT_RAW_DIR,
        now: datetime | None = None) -> Saved:
    """Store one pasted post. Raises :class:`CaptureError` with the reason when it cannot."""
    text = (text or "").replace("\r\n", "\n").strip()
    if not text:
        raise CaptureError("no text to capture")
    if len(text) > MAX_CHARS:
        raise CaptureError(f"text is {len(text):,} characters; paste one post (at most {MAX_CHARS:,})")
    if platform not in PLATFORMS:
        raise CaptureError(f"platform must be one of {', '.join(PLATFORMS)}")
    if url and not url.strip().lower().startswith(("http://", "https://")):
        raise CaptureError("the link must start with http:// or https://")
    if url and (name := _no_model_site(url)):
        raise CaptureError(f"{name} does not allow its text in a language model; its trip reports are collected without one")
    if peak_id and conn.execute("SELECT 1 FROM peaks WHERE peak_id = ?", (peak_id,)).fetchone() is None:
        raise CaptureError(f"unknown peak {peak_id}")
    posted_d, observed_d = _day(posted, "posted date"), _day(observed, "trip date")
    now = now or datetime.now(UTC)
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw = raw_dir / f"{sha[:16]}.txt"
    raw.write_text(text, encoding="utf-8")
    found = _facts(conn, text, peak_id)
    with conn:
        old = conn.execute("SELECT capture_id FROM captures WHERE sha256 = ?", (sha,)).fetchone()
        conn.execute(
            """INSERT INTO captures (sha256, captured_utc, url, platform, author, posted_date, observed_date, peak_id,
                   note, raw_path, n_chars, method_version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(sha256) DO UPDATE SET url = excluded.url, platform = excluded.platform,
                   author = excluded.author, posted_date = excluded.posted_date,
                   observed_date = excluded.observed_date, peak_id = excluded.peak_id, note = excluded.note,
                   raw_path = excluded.raw_path, method_version = excluded.method_version""",
            (sha, now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), (url or "").strip() or None, platform,
             (author or "").strip() or None, posted_d, observed_d, peak_id or None, (note or "").strip() or None,
             str(raw), len(text), METHOD_VERSION))
        cid = conn.execute("SELECT capture_id FROM captures WHERE sha256 = ?", (sha,)).fetchone()[0]
        conn.execute("DELETE FROM capture_facts WHERE capture_id = ?", (cid,))
        conn.executemany(
            """INSERT INTO capture_facts (capture_id, rule_id, rule_version, label, quote, peak_id, peak_how,
                   peak_distance_m, method_version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [(cid, f.rule_id, f.rule_version, f.label, f.quote, f.peak_id, f.peak_how, f.peak_distance_m,
              fx.METHOD_VERSION) for f in found])
    return Saved(cid, old is None, found, raw)


def _host(url: str) -> str:
    try:
        return (urlsplit(url.strip()).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def _no_model_site(url: str) -> str | None:
    """The name of a collected source whose text must stay away from language models (captures are read by one)."""
    host = _host(url)
    for s in load_sources().values():
        if s.allowed and not s.ai_extraction and host and host == _host(s.base_url):
            return s.name
    return None


def _social(host: str) -> str | None:
    return next((p for h, p in SOCIAL.items() if host == h or host.endswith("." + h)), None)


def clean_url(url: str) -> str:
    """The link without tracking codes, which can identify the person who clicked."""
    u = urlsplit(url.strip())
    social = _social(_host(url))
    pairs = [(k, v) for k, v in parse_qsl(u.query)
             if (k in KEEP_QUERY if social else not k.lower().startswith(TRACKING))]
    return urlunsplit((u.scheme, u.netloc, u.path, urlencode(pairs), ""))


@dataclass
class ImportReport:
    new: int = 0
    known: int = 0
    facts: int = 0
    errors: list[str] = field(default_factory=list)


def _file_away(path: Path, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    target, n = folder / path.name, 1
    while target.exists():
        target, n = folder / f"{path.stem}-{n}{path.suffix}", n + 1
    shutil.move(str(path), str(target))


def import_inbox(conn: sqlite3.Connection, inbox: Path = INBOX, raw_dir: Path = DEFAULT_RAW_DIR) -> ImportReport:
    """Store every post the browser button saved, then move its file to ``raw_dir/imported`` (or ``rejected``).

    A post already stored is left alone, so dates or a peak added by hand are kept.
    """
    out = ImportReport()
    for path in sorted(inbox.glob("post-*.json")) if inbox.exists() else []:
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                raise CaptureError("the file is too large for one post")
            d = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(d, dict) or d.get("format") != INBOX_FORMAT or not all(
                    isinstance(d.get(k), str) for k in ("text", "url", "saved_utc")):
                raise CaptureError("not a file from the capture button")
            saved_at = datetime.fromisoformat(d["saved_utc"].replace("Z", "+00:00"))
            text = d["text"].replace("\r\n", "\n").strip()
            sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
            if conn.execute("SELECT 1 FROM captures WHERE sha256 = ?", (sha,)).fetchone():
                out.known += 1
            else:
                url = clean_url(d["url"])
                s = add(conn, text, url=url, platform=_social(_host(url)) or "website", raw_dir=raw_dir, now=saved_at)
                out.new += 1
                out.facts += len(s.facts)
        except (ValueError, UnicodeError) as e:  # CaptureError and bad JSON are ValueErrors
            out.errors.append(f"{path.name}: {e}")
            _file_away(path, raw_dir / "rejected")
        else:
            _file_away(path, raw_dir / "imported")
    return out


def recent(conn: sqlite3.Connection, limit: int = 20) -> list[dict]:
    """Newest captures with their facts, for the Input page and ``mountain capture list``."""
    out = []
    for row in conn.execute("SELECT * FROM captures ORDER BY captured_utc DESC, capture_id DESC LIMIT ?", (limit,)):
        d = dict(row)
        d["facts"] = [dict(f) for f in conn.execute(
            "SELECT rule_id, label, quote, peak_id, peak_how FROM capture_facts WHERE capture_id = ? ORDER BY rule_id",
            (row["capture_id"],))]
        out.append(d)
    return out


def reextract(conn: sqlite3.Connection) -> tuple[int, int]:
    """Facts again from every capture's raw text (after a rule change). Returns (captures, facts)."""
    n_caps = n_facts = 0
    for row in conn.execute("SELECT * FROM captures ORDER BY capture_id").fetchall():
        raw = Path(row["raw_path"])
        if not raw.exists():
            continue
        found = _facts(conn, raw.read_text(encoding="utf-8"), row["peak_id"])
        with conn:
            conn.execute("DELETE FROM capture_facts WHERE capture_id = ?", (row["capture_id"],))
            conn.executemany(
                """INSERT INTO capture_facts (capture_id, rule_id, rule_version, label, quote, peak_id, peak_how,
                       peak_distance_m, method_version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [(row["capture_id"], f.rule_id, f.rule_version, f.label, f.quote, f.peak_id, f.peak_how,
                  f.peak_distance_m, fx.METHOD_VERSION) for f in found])
        n_caps += 1
        n_facts += len(found)
    return n_caps, n_facts
