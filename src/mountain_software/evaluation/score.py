"""Scores for B0 and M1 against labels, with bootstrap uncertainty (P4-03). Standard library and NumPy only.

- ROC AUC: the chance that a randomly picked ``loaded`` label gets a higher
  index than a randomly picked ``scoured`` one (0.5 = no better than a coin,
  ties count half).
- Balanced accuracy: the average of the hit rate on loaded and on scoured
  labels, after turning the index into yes/no with a cut-off chosen on the
  training side.
- Bootstrap: resample the test labels with replacement 1,000 times (fixed
  seed) and read the 5th and 95th percentiles: a 90 % interval. B0 and M1 use
  the same resamples, so their difference is a paired comparison.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

SEED = 20261218
N_BOOT = 1000
MIN_LABELS = 10


def roc_auc(y: list[int] | np.ndarray, score: list[float] | np.ndarray) -> float | None:
    y, s = np.asarray(y), np.asarray(score, dtype=float)
    pos, neg = s[y == 1], s[y == 0]
    if len(pos) == 0 or len(neg) == 0:
        return None
    greater = (pos[:, None] > neg[None, :]).sum()
    ties = (pos[:, None] == neg[None, :]).sum()
    return float((greater + 0.5 * ties) / (len(pos) * len(neg)))


def balanced_accuracy(y, pred) -> float | None:
    y, pred = np.asarray(y), np.asarray(pred)
    if (y == 1).sum() == 0 or (y == 0).sum() == 0:
        return None
    tpr = (pred[y == 1] == 1).mean()
    tnr = (pred[y == 0] == 0).mean()
    return float((tpr + tnr) / 2)


def choose_cutoff(y, score) -> float | None:
    """The cut-off (index >= cut means 'loaded') with the best balanced accuracy on training labels; ties: the lowest."""
    s = np.asarray(score, dtype=float)
    best = None
    for c in sorted(set(s.tolist())):
        ba = balanced_accuracy(y, (s >= c).astype(int))
        if ba is not None and (best is None or ba > best[0]):
            best = (ba, c)
    return None if best is None else best[1]


@dataclass
class Interval:
    value: float | None
    low: float | None
    high: float | None


def _pct(values: list[float]) -> tuple[float | None, float | None]:
    if not values:
        return None, None
    return float(np.percentile(values, 5)), float(np.percentile(values, 95))


def bootstrap_auc(y, b0, m1, n: int = N_BOOT, seed: int = SEED) -> dict:
    """Paired bootstrap of AUC for B0 and M1 and of their difference (M1 minus B0)."""
    y, b0, m1 = np.asarray(y), np.asarray(b0, dtype=float), np.asarray(m1, dtype=float)
    rng = np.random.default_rng(seed)
    a_b0, a_m1, diff, skipped = [], [], [], 0
    for _ in range(n):
        i = rng.integers(0, len(y), len(y))
        ab, am = roc_auc(y[i], b0[i]), roc_auc(y[i], m1[i])
        if ab is None or am is None:
            skipped += 1  # a resample with only one class has no AUC
            continue
        a_b0.append(ab)
        a_m1.append(am)
        diff.append(am - ab)
    return {
        "b0": Interval(roc_auc(y, b0), *_pct(a_b0)),
        "m1": Interval(roc_auc(y, m1), *_pct(a_m1)),
        "m1_minus_b0": Interval(None if roc_auc(y, m1) is None else roc_auc(y, m1) - roc_auc(y, b0), *_pct(diff)),
        "m1_better_share": float(np.mean([d > 0 for d in diff])) if diff else None,
        "resamples_used": len(diff),
        "resamples_skipped": skipped,
    }
