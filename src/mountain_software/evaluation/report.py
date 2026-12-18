"""``mountain evaluate``: score B0 and M1 against reviewed labels and write a research-log note (P4-03).

The note is written every time, also when there are too few labels: then it
says "not enough labels (n)" with the counts, so the state of the evidence is
always on record.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from ..exposure import index as ex
from . import dataset as ds
from . import score as sc
from . import splits as sp

METHOD_VERSION = "b0-vs-m1-eval-v1"
DEFAULT_DIR = Path("docs/research-log")


@dataclass
class SplitResult:
    name: str
    n_train: int
    n_test: int
    test_loaded: int
    test_scoured: int
    dropped: int
    auc: dict | None = None
    balanced_accuracy: dict = field(default_factory=dict)
    note: str = ""


@dataclass
class Evaluation:
    created_utc: str
    data: ds.Dataset
    status: str  # 'scored' or 'not enough labels (n)'
    all_labels: dict | None = None
    splits: list[SplitResult] = field(default_factory=list)

    @property
    def usable(self) -> int:
        return len(self.data.rows)


def _split_result(s: sp.Split) -> SplitResult:
    y = [r.label for r in s.test]
    r = SplitResult(s.name, len(s.train), len(s.test), sum(y), len(y) - sum(y), s.dropped)
    if not s.test or len(set(y)) < 2:
        r.note = "test side has only one class (or none): no AUC"
        return r
    r.auc = sc.bootstrap_auc(y, [x.b0 for x in s.test], [x.m1 for x in s.test])
    ytr = [x.label for x in s.train]
    if len(set(ytr)) < 2:
        r.note = "training side has only one class: no cut-off, no balanced accuracy"
        return r
    for name in ("b0", "m1"):
        cut = sc.choose_cutoff(ytr, [getattr(x, name) for x in s.train])
        pred = [int(getattr(x, name) >= cut) for x in s.test]
        r.balanced_accuracy[name] = {"cutoff": cut, "value": sc.balanced_accuracy(y, pred)}
    return r


def evaluate(conn: sqlite3.Connection, params: ex.ExposureParams | None = None, now: datetime | None = None) -> Evaluation:
    data = ds.build(conn, params)
    stamp = (now or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ")
    n = len(data.rows)
    if n < sc.MIN_LABELS:
        return Evaluation(stamp, data, f"not enough labels ({n})")
    y = [r.label for r in data.rows]
    e = Evaluation(stamp, data, "scored")
    if len(set(y)) == 2:
        e.all_labels = sc.bootstrap_auc(y, [r.b0 for r in data.rows], [r.m1 for r in data.rows])
    e.splits = [_split_result(sp.chronological(data.rows))] + [_split_result(s) for s in sp.leave_one_group_out(data.rows)]
    return e


def _f(x, digits=2) -> str:
    return "-" if x is None else f"{x:.{digits}f}"


def _auc_line(label: str, a: dict) -> list[str]:
    return [
        f"| {label} | B0 {_f(a['b0'].value)} ({_f(a['b0'].low)} to {_f(a['b0'].high)}) "
        f"| M1 {_f(a['m1'].value)} ({_f(a['m1'].low)} to {_f(a['m1'].high)}) "
        f"| {_f(a['m1_minus_b0'].value)} ({_f(a['m1_minus_b0'].low)} to {_f(a['m1_minus_b0'].high)}) "
        f"| {_f(a['m1_better_share'])} |"
    ]


def render(e: Evaluation) -> str:
    d = e.data
    counts = ", ".join(f"{k} {v}" for k, v in sorted(d.label_counts.items())) or "none"
    unusable = "; ".join(f"{k}: {v}" for k, v in sorted(d.unusable.items())) or "none"
    lines = [
        f"# B0 vs M1 against reviewed wind-effect labels ({e.created_utc[:10]})",
        "",
        f"Written by `mountain evaluate` ({METHOD_VERSION}) at {e.created_utc}. Exploratory research output: "
        "relative exposure to potential wind loading, not a hazard rating.",
        "",
        "## Question",
        "",
        "Does the terrain index M1 (Sx shelter times wind able to move snow) separate places seen loaded from places "
        "seen scoured better than the aspect rule B0 (slope faces away from the wind)?",
        "",
        "## Method",
        "",
        "- Labels: reviewed observations (`needs_review = 0`) with `wind_effect` loaded (1) or scoured (0), within "
        "300 m of a route point. `mixed` and `none_seen` are counted, not scored.",
        "- Each label is scored at its nearest route point with B0 and M1 computed as of the observation time "
        "(rounded down to the hour), using only model runs published by then.",
        "- M1 is its relative index within the route run (0..1); B0 is the fraction of window hours the point was "
        "leeward.",
        f"- ROC AUC with a paired bootstrap ({sc.N_BOOT} resamples, seed {sc.SEED}), 90 % intervals; balanced "
        "accuracy with the cut-off chosen on the training side only.",
        f"- Splits: chronological (about {int(sp.TEST_FRACTION * 100)} % latest labels test, whole local days, "
        f"{sp.EMBARGO_DAYS}-day embargo after the cut) and leave one region out (Sir Douglas and FHR are one region).",
        f"- At least {sc.MIN_LABELS} usable labels are needed to score.",
        "",
        "## Data",
        "",
        f"- Reviewed labels by type: {counts}.",
        f"- Draft observations not yet reviewed (left out): {d.draft_skipped}.",
        f"- Usable scored labels: {e.usable} (loaded {sum(r.label for r in d.rows)}, "
        f"scoured {e.usable - sum(r.label for r in d.rows)}).",
        f"- Loaded or scoured labels that could not be used: {unusable}.",
        "",
        "## Result",
        "",
    ]
    if e.status != "scored":
        lines += [f"**{e.status}.** Nothing is scored until there are at least {sc.MIN_LABELS} usable labels. "
                  "The counts above say where labels are missing.", ""]
    else:
        lines += ["ROC AUC (90 % interval). 0.5 = no better than chance.", "",
                  "| Labels | B0 | M1 | M1 minus B0 | share of resamples with M1 > B0 |", "|---|---|---|---|---|"]
        if e.all_labels:
            lines += _auc_line(f"all usable ({e.usable}), no holdout", e.all_labels)
        for s in e.splits:
            if s.auc:
                lines += _auc_line(f"{s.name}: test {s.n_test} ({s.test_loaded} loaded)", s.auc)
        lines += ["", "Balanced accuracy on the test side (cut-off from the training side):", ""]
        for s in e.splits:
            if s.balanced_accuracy:
                lines.append(f"- {s.name}: B0 {_f(s.balanced_accuracy['b0']['value'])}, "
                             f"M1 {_f(s.balanced_accuracy['m1']['value'])}")
            else:
                lines.append(f"- {s.name}: {s.note or 'not scored'} (test {s.n_test}, dropped by embargo {s.dropped})")
        lines.append("")
    lines += [
        "## Interpretation",
        "",
        ("Not enough labels to say anything about B0 against M1."
         if e.status != "scored" else
         "Read the intervals, not the point values: an interval that includes 0.5 (for one method) or 0 (for the "
         "difference) means the labels cannot tell the methods apart. With this few labels from few storms, treat "
         "any difference as a lead to test with new labels, not as a finding."),
        "",
        "## Limits",
        "",
        "- Labels come from few people, places and days; storms are not independent of each other.",
        "- MIN labels were proposed by keyword rules and accepted by one reviewer; location error can be up to "
        "300 m to the scored point.",
        "- Model weather (HRDPS, 2.5 km) does not resolve gullies or ridges; Sx comes from a 30 m DEM.",
        "- B0 and M1 parameters come from the literature (D32-D43), not fitted to these labels; changing them after "
        "seeing this result would use the test labels to tune.",
        "",
    ]
    return "\n".join(lines)


def write(e: Evaluation, out_dir: Path = DEFAULT_DIR) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{e.created_utc[:10]}-b0-vs-m1.md"
    path.write_text(render(e), encoding="utf-8", newline="\n")
    return path
