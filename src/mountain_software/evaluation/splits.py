"""Train/test splits that respect time and place (P4-03).

Random splits lie with mountain data: two labels from the same storm on
neighbouring ridges share their weather, so one in training and one in
testing lets the test peek at the answer. Two honest splits:

- **chronological**: everything before a cut date trains, everything after
  tests; labels in the 3 days after the cut are dropped (an embargo),
  because a 72 h weather window reaches back across the cut. Whole local
  days stay on one side, so observations from one day in one area (Sir
  Douglas and FHR included) are never split.
- **leave one region out**: each region in turn is the test set. Routes in
  one region share weather cells; Sir Douglas and FHR are both 'burstall',
  so they are always on the same side.

B0 and M1 have no fitted weights. Training data is used only to choose the
cut-off that turns an index into a yes/no for balanced accuracy; ROC AUC needs
no cut-off and is measured on the test side only.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ..observations.schema import LOCAL_TZ
from .dataset import FMT, Row

EMBARGO_DAYS = 3
TEST_FRACTION = 0.3


@dataclass
class Split:
    name: str
    train: list[Row]
    test: list[Row]
    dropped: int = 0


def local_day(r: Row):
    return datetime.strptime(r.observed_utc, FMT).replace(tzinfo=UTC).astimezone(LOCAL_TZ).date()


def chronological(rows: list[Row], test_fraction: float = TEST_FRACTION, embargo_days: int = EMBARGO_DAYS) -> Split:
    days = sorted({local_day(r) for r in rows})
    if len(days) < 2:
        return Split("chronological", [], [], len(rows))
    # Cut between whole days so that about test_fraction of the labels are after it.
    target = len(rows) * (1 - test_fraction)
    count, cut = 0, days[-1]
    for day in days:
        count += sum(1 for r in rows if local_day(r) == day)
        if count >= target:
            cut = day
            break
    if cut == days[-1]:
        cut = days[-2]
    train = [r for r in rows if local_day(r) <= cut]
    later = [r for r in rows if local_day(r) > cut]
    test = [r for r in later if local_day(r) > cut + timedelta(days=embargo_days)]
    return Split(f"chronological (train to {cut}, test after {cut + timedelta(days=embargo_days)})", train, test,
                 len(later) - len(test))


def leave_one_group_out(rows: list[Row]) -> list[Split]:
    groups = sorted({r.group for r in rows})
    return [Split(f"hold out {g}", [r for r in rows if r.group != g], [r for r in rows if r.group == g])
            for g in groups]
