# P4-03: B0 vs M1 scoring harness

Status: see `tasks/backlog.md` · Size: L · Depends on: P3-02

## Goal

Answer the research question as honestly as the labels allow: compare B0 and M1 against reviewed `wind_effect` labels with chronological and region holdouts and bootstrap uncertainty.

## Context (read before starting)

- Archived spec section 3 (evaluation rules): chronological splits, hold out a whole region, Sir Douglas and FHR together.
- `exposure/scan.py` runs B0/M1 daily over a range.
- Plan from 2026-12-16: `evaluation/` splits, scoring, report.

## Steps

1. `evaluation/dataset.py`: join each labelled observation (loaded or scoured only; mixed and none_seen reported separately) to the exposure score at its nearest point for the as-of time just before the observation.
2. `evaluation/splits.py`: chronological split and leave-one-region-out.
3. `evaluation/score.py`: balanced accuracy and ROC AUC for M1 (continuous) and B0 (fraction leeward), 1,000-sample bootstrap 90 % intervals, and a paired comparison. Standard library plus NumPy; scikit-learn only if justified in decisions.
4. Below 10 usable labels: output 'not enough labels' with the count, and still write the report.
5. `mountain evaluate` writes `docs/research-log/<date>-b0-vs-m1.md` with method, data, result, interpretation, limits.

## Acceptance criteria

- [ ] Splits never put Sir Douglas and FHR on different sides (test).
- [ ] No label is scored with exposure computed from data after the observation (test).
- [ ] Bootstrap is reproducible with a fixed seed.
- [ ] With 3 fixture labels the report says 'not enough labels (3)'.
- [ ] `uv run pytest -q` passes; `tests/test_wording.py` passes.
- [ ] Decisions recorded in `docs/decisions.md`; `docs/architecture.md` updated if a table, package or command was added.

## Verify

```bash
uv run pytest -q tests/test_evaluation.py
uv run mountain evaluate
uv run pytest -q
```

## Out of scope

- M2 learned weights (upgrade v2).

## Needs McKinley

None.

## Teach after

- Train/test splits and why random splits lie with spatial data.
- What a confidence interval from a bootstrap means.
