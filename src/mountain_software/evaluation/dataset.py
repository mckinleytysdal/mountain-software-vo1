"""Labelled observations joined to B0 and M1 at the moment of the observation (P4-03).

Analogy: grading a forecaster fairly. For each thing someone saw on the
mountain, we ask what B0 and M1 would have said just before, using only the
weather published by then, at the route point nearest to where it was seen.

Which labels count:

- ``loaded`` (1) and ``scoured`` (0): the two classes scored;
- ``mixed`` and ``none_seen``: counted and reported, not scored (neither
  says which side of the loading/scouring question the spot was on);
- only reviewed observations (``needs_review = 0``), within 300 m of a route
  point (the observation store's link distance).

Exposure is computed for each label at ``as_of`` = the observation time
rounded down to the hour (a date-only observation: local midnight, so only
the day before counts). ``route_exposure`` uses only model runs published by
``as_of``, so no label is scored with data from after it was seen.
"""

from __future__ import annotations

import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime

from ..exposure import index as ex

SCORED = {"loaded": 1, "scoured": 0}
REPORTED = ("mixed", "none_seen")
FMT = "%Y-%m-%dT%H:%M:%SZ"


@dataclass(frozen=True)
class Row:
    obs_key: str
    observed_utc: str
    as_of_utc: str
    region_id: str
    group: str  # holdout unit: the region (Sir Douglas and FHR share 'burstall')
    route_id: str
    seq: int
    label: int  # 1 loaded, 0 scoured
    m1: float  # M1 relative index at the point, 0..1 within the run
    b0: float  # B0 fraction of hours the point was leeward, 0..1
    m1_raw: float
    source_type: str


@dataclass
class Dataset:
    rows: list[Row] = field(default_factory=list)
    label_counts: Counter = field(default_factory=Counter)  # every reviewed label, scored or not
    unusable: Counter = field(default_factory=Counter)  # reason -> count, for scored classes only
    draft_skipped: int = 0


def hour_floor(t: datetime) -> datetime:
    return t.replace(minute=0, second=0, microsecond=0)


def build(conn: sqlite3.Connection, params: ex.ExposureParams | None = None) -> Dataset:
    p = params or ex.ExposureParams()
    d = Dataset()
    d.draft_skipped = conn.execute("SELECT COUNT(*) FROM observations WHERE needs_review = 1").fetchone()[0]
    obs = conn.execute(
        """SELECT o.obs_key, o.observed_at_utc, o.wind_effect, o.source_type,
                  COALESCE(o.route_id, o.nearest_route_id) AS route_id, o.nearest_route_id, o.nearest_seq,
                  r.region_id
           FROM observations o LEFT JOIN routes r ON r.route_id = COALESCE(o.route_id, o.nearest_route_id)
           WHERE o.needs_review = 0 ORDER BY o.observed_at_utc, o.obs_key"""
    ).fetchall()
    cache: dict[tuple[str, str], dict[int, tuple[float | None, float | None, float | None]]] = {}
    for key, observed, effect, source, route_id, near_route, near_seq, region_id in obs:
        d.label_counts[effect] += 1
        if effect not in SCORED:
            continue
        if near_route is None or near_seq is None:
            d.unusable["more than 300 m from any route point (or no location)"] += 1
            continue
        if route_id != near_route:
            d.unusable["nearest route point is on a different route than the one named"] += 1
            continue
        as_of = hour_floor(datetime.strptime(observed, FMT).replace(tzinfo=UTC))
        stamp = as_of.strftime(FMT)
        if (route_id, stamp) not in cache:
            try:
                run = ex.route_exposure(conn, route_id, as_of, p)
            except ValueError:
                cache[(route_id, stamp)] = {}
            else:
                m1r = ex.relative_rank([r.m1_net for r in run.points])
                cache[(route_id, stamp)] = {
                    r.seq: (m1, r.b0_leeward_fraction, r.m1_net) for r, m1 in zip(run.points, m1r)
                }
        scores = cache[(route_id, stamp)]
        if not scores:
            d.unusable["route has no terrain features or weather cells"] += 1
            continue
        m1, b0, raw = scores.get(near_seq, (None, None, None))
        if m1 is None or b0 is None:
            d.unusable["no weather known before the observation, or M1 had no transport to rank"] += 1
            continue
        d.rows.append(Row(key, observed, stamp, region_id, group_for(region_id), route_id, near_seq,
                          SCORED[effect], m1, b0, raw, source))
    return d


def group_for(region_id: str) -> str:
    """Holdout unit. Routes in one region share weather cells, so the region is the unit; Sir Douglas and the
    French-Haig-Robertson traverse are both in 'burstall' and so always travel together."""
    return region_id
