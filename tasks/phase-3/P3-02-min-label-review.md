# P3-02: MIN wind-loading label candidates and review

Status: see `tasks/backlog.md` · Size: L · Depends on: P2-02, P3-01

## Goal

Turn MIN reports into candidate `wind_effect` labels with simple, visible rules, and let McKinley accept or reject each one in the app. Accepted labels become observations. This unblocks the research question (needs at least 10 labels).

## Context (read before starting)

- Plan from 2026-12-16 (project memory, 'next milestone'): `labels/contract.py`, rules, matching, candidates, Streamlit review page.
- Observation schema already has `source_type = "min_report"` and `wind_effect`.

## Steps

1. Migration: `label_candidates` (candidate_id, submission_id, rule_id, rule_version, proposed_wind_effect, evidence_quote <= 200 chars, nearest route or peak point and distance, review_status todo/accepted/rejected, reviewed_utc, note).
2. `labels/rules.py`: keyword and field rules (for example 'wind slab', 'wind loaded', 'cornice', 'scoured', 'wind affected', 'sastrugi'), each with an id, version and the label it proposes. Negations ('no wind effect') handled.
3. `labels/match.py`: link each submission to the nearest route or peak point within 2 km; outside that, keep it as region-level context only.
4. `labels/promote.py`: an accepted candidate becomes an observation (source_type min_report, confidence medium, link as evidence, observed time from the submission).
5. App review page: one candidate at a time, showing the evidence quote, map point, link, proposed label; buttons accept, reject, change label.
6. CLI: `mountain labels propose` and `mountain labels stats`.

## Acceptance criteria

- [x] Each rule has a unit test with a positive, a negative and a negated example.
- [x] Re-running propose does not duplicate candidates and does not reset reviewed ones.
- [x] Promoting is idempotent and links back to the candidate.
- [x] `mountain labels stats` prints counts by status and label.
- [x] `uv run pytest -q` passes; `tests/test_wording.py` passes.
- [x] Decisions recorded in `docs/decisions.md`; `docs/architecture.md` updated if a table, package or command was added.

## Verify

```bash
uv run pytest -q tests/test_labels.py
uv run mountain labels propose
uv run mountain labels stats
uv run pytest -q
```

## Out of scope

- LLM extraction (upgrade v2).
- Automatic acceptance of any candidate.

## Needs McKinley

None.

## Teach after

- Rules vs learned models.
- Why a human reviews every label (garbage in, garbage out).
