"""Propose label candidates from stored MIN reports, and record a person's review (P3-02).

One candidate per (report, rule). Proposing again refreshes candidates
still waiting for review and never touches reviewed ones, so a rerun adds
no duplicates and loses no decisions.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from ..observations.schema import WIND_EFFECTS
from ..times import to_text
from . import match as mt
from . import rules as rl

STATUSES = ("todo", "accepted", "rejected")

log = logging.getLogger(__name__)


def _now(now: datetime | None = None) -> str:
    return to_text(now or datetime.now(UTC))


def report_text(raw_path: str | None) -> str | None:
    """The free text of a report (title excluded), from its git-ignored raw detail file. None if the file is gone
    or damaged."""
    if not raw_path or not Path(raw_path).exists():
        return None
    try:
        detail = json.loads(Path(raw_path).read_bytes())
    except ValueError as exc:
        log.warning("%s: damaged raw report (%s); collect MIN reports with --refresh to replace it", raw_path, exc)
        return None
    if not isinstance(detail, dict):
        return None
    parts = [detail["comments"]] if isinstance(detail.get("comments"), str) else []  # data schema 3
    for ob in (detail.get("observations") or {}).values():
        if isinstance(ob, dict) and isinstance(ob.get("comment"), str):
            parts.append(ob["comment"])
    return "\n".join(parts)


@dataclass
class ProposeReport:
    reports: int = 0
    without_text: int = 0
    new: int = 0
    refreshed: int = 0
    kept_reviewed: int = 0
    by_rule: Counter = field(default_factory=Counter)


def propose(conn: sqlite3.Connection, now: datetime | None = None) -> ProposeReport:
    out = ProposeReport()
    stamp = _now(now)
    subs = conn.execute(
        "SELECT submission_id, lat, lon, raw_path, wind_json FROM min_submissions ORDER BY observed_utc, submission_id"
    ).fetchall()
    with conn:
        for sid, lat, lon, raw_path, wind_json in subs:
            out.reports += 1
            text = report_text(raw_path)
            if text is None:
                out.without_text += 1
            hits = rl.apply_all(text or "", json.loads(wind_json or "{}"))
            if not hits:
                continue
            m = mt.nearest(conn, lat, lon)
            for h in hits:
                out.by_rule[h.rule_id] += 1
                row = conn.execute(
                    "SELECT review_status FROM label_candidates WHERE submission_id = ? AND rule_id = ?", (sid, h.rule_id)
                ).fetchone()
                if row and row[0] != "todo":
                    out.kept_reviewed += 1
                    continue
                values = (h.rule_version, h.label, h.quote, m.kind, m.target_id, m.point, m.distance_m, m.peak_id, stamp)
                if row:
                    conn.execute(
                        """UPDATE label_candidates SET rule_version = ?, proposed_wind_effect = ?, evidence_quote = ?,
                               match_kind = ?, match_id = ?, match_point = ?, distance_m = ?, peak_id = ?, proposed_utc = ?
                           WHERE submission_id = ? AND rule_id = ? AND review_status = 'todo'""",
                        (*values, sid, h.rule_id),
                    )
                    out.refreshed += 1
                else:
                    conn.execute(
                        """INSERT INTO label_candidates (submission_id, rule_id, rule_version, proposed_wind_effect,
                               evidence_quote, match_kind, match_id, match_point, distance_m, peak_id, proposed_utc)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (sid, h.rule_id, *values),
                    )
                    out.new += 1
    return out


def review(
    conn: sqlite3.Connection,
    candidate_id: int,
    status: str,
    final_wind_effect: str | None = None,
    note: str | None = None,
    now: datetime | None = None,
) -> None:
    """Record a decision. ``final_wind_effect`` changes the label when accepting; default is the proposed one."""
    if status not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)}")
    if final_wind_effect is not None and final_wind_effect not in WIND_EFFECTS:
        raise ValueError(f"label must be one of {', '.join(WIND_EFFECTS)}")
    row = conn.execute("SELECT proposed_wind_effect FROM label_candidates WHERE candidate_id = ?", (candidate_id,)).fetchone()
    if row is None:
        raise KeyError(f"no candidate {candidate_id}")
    final = (final_wind_effect or row[0]) if status == "accepted" else None
    with conn:
        conn.execute(
            """UPDATE label_candidates SET review_status = ?, final_wind_effect = ?, note = ?, reviewed_utc = ?
               WHERE candidate_id = ?""",
            (status, final, note or None, None if status == "todo" else _now(now), candidate_id),
        )


def next_todo(conn: sqlite3.Connection) -> sqlite3.Row | None:
    """The next candidate to review: matched ones first (nearest), then region-level, newest report first."""
    return conn.execute(
        """SELECT c.*, s.title, s.url, s.author, s.observed_utc, s.published_utc, s.region_id, s.lat, s.lon
           FROM label_candidates c JOIN min_submissions s USING (submission_id)
           WHERE c.review_status = 'todo'
           ORDER BY c.match_kind = 'region', c.distance_m, s.observed_utc DESC, c.candidate_id LIMIT 1"""
    ).fetchone()


def stats(conn: sqlite3.Connection) -> dict:
    """Counts by status and label, and how many reviewed labels exist for scoring."""
    by_status = dict(conn.execute("SELECT review_status, COUNT(*) FROM label_candidates GROUP BY review_status").fetchall())
    by_label = conn.execute(
        """SELECT review_status, COALESCE(final_wind_effect, proposed_wind_effect), COUNT(*) FROM label_candidates
           GROUP BY 1, 2 ORDER BY 1, 2"""
    ).fetchall()
    by_match = dict(conn.execute("SELECT match_kind, COUNT(*) FROM label_candidates GROUP BY match_kind").fetchall())
    promoted = conn.execute("SELECT COUNT(*) FROM observations WHERE obs_key LIKE 'min-%'").fetchone()[0]
    return {
        "by_status": {s: by_status.get(s, 0) for s in STATUSES},
        "by_label": [tuple(r) for r in by_label],
        "by_match": by_match,
        "reports_with_candidates": conn.execute("SELECT COUNT(DISTINCT submission_id) FROM label_candidates").fetchone()[0],
        "promoted_observations": promoted,
    }
