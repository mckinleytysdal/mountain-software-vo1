"""Accepted candidates become observations (P3-02).

All accepted candidates of one report make one observation, key
``min-<submission_id>``:

- one accepted label: that label;
- loaded, scoured or mixed together: ``mixed`` (wind changed the surface both ways);
- none_seen together with any wind label: a conflict, so nothing is promoted
  and the report is listed for a second look;
- a report with no accepted label left loses its observation.

Running promote again gives the same rows (idempotent). The observation
holds the report's link, never its text, and each accepted candidate stores
the ``obs_key`` it went into.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime

from ..observations.schema import LOCAL_TZ, parse_observation
from ..observations.store import store_observations

WIND = {"loaded", "scoured", "mixed"}


def combine(labels: set[str]) -> str | None:
    """One label from a report's accepted labels, or None (nothing to promote, or a conflict)."""
    labels = labels - {"unknown"}
    if not labels or ("none_seen" in labels and labels & WIND):
        return None
    if len(labels) == 1:
        return next(iter(labels))
    return "mixed"


def _time_precision(observed_utc: str) -> str:
    local = datetime.strptime(observed_utc, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).astimezone(LOCAL_TZ)
    # The MIN form's date picker stores local midnight when no time was given.
    return "day" if (local.hour, local.minute, local.second) == (0, 0, 0) else "hour"


@dataclass
class PromoteReport:
    promoted: int = 0
    removed: int = 0
    conflicts: list[str] = field(default_factory=list)


def promote(conn: sqlite3.Connection, submission_ids: list[str] | None = None) -> PromoteReport:
    out = PromoteReport()
    if submission_ids is None:
        submission_ids = [r[0] for r in conn.execute("SELECT DISTINCT submission_id FROM label_candidates ORDER BY 1")]
    for sid in submission_ids:
        accepted = conn.execute(
            "SELECT candidate_id, rule_id, final_wind_effect, match_kind, match_id, peak_id FROM label_candidates "
            "WHERE submission_id = ? AND review_status = 'accepted' ORDER BY candidate_id",
            (sid,),
        ).fetchall()
        key = f"min-{sid}"
        label = combine({a[2] for a in accepted})
        if label is None:
            if accepted and (({a[2] for a in accepted} - {"unknown"})):
                out.conflicts.append(sid)
            with conn:
                n = conn.execute("DELETE FROM observations WHERE obs_key = ?", (key,)).rowcount
                conn.execute("UPDATE label_candidates SET obs_key = NULL WHERE submission_id = ?", (sid,))
            out.removed += n
            continue
        s = conn.execute(
            "SELECT title, url, author, observed_utc, published_utc, lat, lon FROM min_submissions WHERE submission_id = ?",
            (sid,),
        ).fetchone()
        route = next((a[4] for a in accepted if a[3] == "route"), None)
        peak = next((a[5] for a in accepted if a[5]), None)
        rules = ", ".join(sorted({a[1] for a in accepted}))
        obs = parse_observation({
            "obs_key": key,
            "source_type": "min_report",
            "observer": s[2] or "MIN user",
            "observed_at": s[3],
            "published_at": s[4],
            "time_precision": _time_precision(s[3]),
            "confidence": "medium",
            "peak_id": peak,
            "route_id": route,
            "lat": s[5],
            "lon": s[6],
            "wind_effect": label,
            "sentence": f'Mountain Information Network report "{s[0]}": reviewed wind effect {label} (rules: {rules}).',
            "evidence": [{"kind": "link", "url": s[1], "author": s[2], "published": s[4],
                          "note": "candidates " + ", ".join(str(a[0]) for a in accepted)}],
        })
        store_observations(conn, [obs])
        with conn:
            conn.execute("UPDATE label_candidates SET obs_key = NULL WHERE submission_id = ?", (sid,))
            conn.executemany("UPDATE label_candidates SET obs_key = ? WHERE candidate_id = ?",
                             [(key, a[0]) for a in accepted])
        out.promoted += 1
    return out
