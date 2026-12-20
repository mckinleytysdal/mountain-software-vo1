"""Full-text search over everything the database holds about the mountains (P6-04, D81).

One SQLite FTS5 table, ``search_index`` (migration 18), with one row per searchable thing:

- ``peak``: a peak's name and region;
- ``web_report``: a web report's title, place, activity and author, plus the quotes of its facts;
- ``min_report``: a Mountain Information Network report's title, author and observation types,
  plus the quotes of its label candidates;
- ``observation``: a field observation's sentence, location note and evidence quotes;
- ``capture``: a post captured by hand (P6-05): platform, author, note and fact quotes, never
  the pasted text.

Only what is already stored is indexed: titles, metadata and quotes of at most 200 characters.
Report text is never stored (D78), so it is never searched. The index is rebuilt from those
tables whenever their content changes (a signature of row counts and newest times), which takes
well under a second at this size, so it never goes stale and needs no scheduler.

Words are matched with the Porter stemmer ("loaded" finds "loading"), accents ignored. Every word
of the query must appear (AND); a trailing ``*`` matches a prefix.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

METHOD_VERSION = "search-fts5-v2"
KINDS = ("peak", "web_report", "min_report", "observation", "capture")

_SIGNATURE = """
SELECT (SELECT COUNT(*) || '/' || COALESCE(MAX(peak_id), '') FROM peaks) || '|' ||
       (SELECT COUNT(*) || '/' || COALESCE(MAX(fetched_utc), '') FROM web_reports) || '|' ||
       (SELECT COUNT(*) || '/' || COALESCE(SUM(length(quote)), 0) FROM web_facts) || '|' ||
       (SELECT COUNT(*) || '/' || COALESCE(MAX(fetched_utc), '') FROM min_submissions) || '|' ||
       (SELECT COUNT(*) || '/' || COALESCE(SUM(length(evidence_quote)), 0) FROM label_candidates) || '|' ||
       (SELECT COUNT(*) || '/' || COALESCE(MAX(loaded_at_utc), '') FROM observations) || '|' ||
       (SELECT COUNT(*) FROM observation_evidence) || '|' ||
       (SELECT COUNT(*) || '/' || COALESCE(MAX(captured_utc), '') || '/' || COALESCE(SUM(length(COALESCE(note, ''))), 0)
          FROM captures) || '|' ||
       (SELECT COUNT(*) || '/' || COALESCE(SUM(length(quote)), 0) FROM capture_facts)
"""

_ROWS = """
SELECT 'peak', p.peak_id, p.peak_id, NULL, NULL, p.name,
       COALESCE(r.name, '') || CASE WHEN p.is_11000er = 1 THEN ' 11,000er' ELSE '' END
  FROM peaks p LEFT JOIN regions r USING (region_id)
UNION ALL
SELECT 'web_report', w.url, (SELECT f.peak_id FROM web_facts f WHERE f.url = w.url AND f.peak_id IS NOT NULL
                              ORDER BY f.rule_id LIMIT 1),
       COALESCE(w.observed_date, w.published_date), w.url, COALESCE(w.title, ''),
       concat_ws(' ', w.location_text, w.kind, w.author,
                 (SELECT group_concat(f.quote, ' ') FROM web_facts f WHERE f.url = w.url))
  FROM web_reports w
UNION ALL
SELECT 'min_report', m.submission_id, (SELECT c.peak_id FROM label_candidates c
                                        WHERE c.submission_id = m.submission_id AND c.peak_id IS NOT NULL LIMIT 1),
       substr(m.observed_utc, 1, 10), m.url, m.title,
       concat_ws(' ', m.author, m.obs_types,
                 (SELECT group_concat(c.evidence_quote, ' ') FROM label_candidates c
                   WHERE c.submission_id = m.submission_id))
  FROM min_submissions m
UNION ALL
SELECT 'observation', o.obs_key, o.peak_id, substr(o.observed_at_utc, 1, 10),
       (SELECT e.url FROM observation_evidence e WHERE e.obs_key = o.obs_key AND e.url IS NOT NULL LIMIT 1),
       concat_ws(' ', o.landform, o.wind_effect, o.location_note),
       concat_ws(' ', o.sentence, o.observer,
                 (SELECT group_concat(e.text, ' ') FROM observation_evidence e WHERE e.obs_key = o.obs_key))
  FROM observations o
UNION ALL
SELECT 'capture', CAST(c.capture_id AS TEXT),
       COALESCE(c.peak_id, (SELECT f.peak_id FROM capture_facts f WHERE f.capture_id = c.capture_id
                             AND f.peak_id IS NOT NULL LIMIT 1)),
       COALESCE(c.observed_date, c.posted_date, substr(c.captured_utc, 1, 10)), c.url,
       concat_ws(' ', c.platform, 'post', 'by', c.author),
       concat_ws(' ', c.note, (SELECT group_concat(f.quote, ' ') FROM capture_facts f WHERE f.capture_id = c.capture_id))
  FROM captures c
"""


@dataclass(frozen=True)
class Hit:
    kind: str
    ref: str
    peak_id: str | None
    day: str | None
    url: str | None
    title: str
    snippet: str
    rank: float


def _signature(conn: sqlite3.Connection) -> str:
    return conn.execute(_SIGNATURE).fetchone()[0]


def ensure_index(conn: sqlite3.Connection, force: bool = False) -> bool:
    """Build or rebuild the index when the source tables changed. Returns True if it rebuilt."""
    sig = f"{METHOD_VERSION}:{_signature(conn)}"
    old = conn.execute("SELECT value FROM search_meta WHERE key = 'signature'").fetchone()
    if not force and old and old[0] == sig:
        return False
    with conn:
        conn.execute("DELETE FROM search_index")
        conn.execute("INSERT INTO search_index (kind, ref, peak_id, day, url, title, body) " + _ROWS)
        conn.execute("INSERT INTO search_meta (key, value) VALUES ('signature', ?) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (sig,))
    return True


def to_match(query: str) -> str:
    """Plain words to an FTS5 query: every word must appear; ``word*`` is a prefix; no operators."""
    terms = []
    for tok in re.findall(r"[\w'-]+\*?", query or ""):
        star = tok.endswith("*")
        word = tok.rstrip("*").replace('"', "")
        if word:
            terms.append(f'"{word}"' + ("*" if star else ""))
    return " ".join(terms)


def search(conn: sqlite3.Connection, query: str, *, kind: str | None = None, peak_id: str | None = None,
           since: str | None = None, limit: int = 50) -> list[Hit]:
    """Best matches first (BM25, title weighted 3 to 1 over body)."""
    match = to_match(query)
    if not match:
        return []
    ensure_index(conn)
    sql = ["SELECT kind, ref, peak_id, day, url, title, snippet(search_index, 6, '[', ']', ' … ', 14),",
           "       bm25(search_index, 0, 0, 0, 0, 0, 3.0, 1.0) AS rank",
           "  FROM search_index WHERE search_index MATCH ?"]
    params: list = [match]
    if kind:
        sql.append("AND kind = ?")
        params.append(kind)
    if peak_id:
        sql.append("AND peak_id = ?")
        params.append(peak_id)
    if since:
        sql.append("AND day >= ?")
        params.append(since)
    sql.append("ORDER BY rank LIMIT ?")
    params.append(limit)
    return [Hit(*row) for row in conn.execute("\n".join(sql), params)]


def counts(conn: sqlite3.Connection) -> dict[str, int]:
    ensure_index(conn)
    return {k: n for k, n in conn.execute("SELECT kind, COUNT(*) FROM search_index GROUP BY kind")}


def peak_ids(conn: sqlite3.Connection) -> list[str]:
    return [r[0] for r in conn.execute("SELECT peak_id FROM peaks ORDER BY peak_id")]
