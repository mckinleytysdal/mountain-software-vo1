# P5-01: App v1: multipage Streamlit

Status: see `tasks/backlog.md` · Size: L · Depends on: P4-02, P4-04, P3-02

## Goal

Restructure the single-file app into a clear multipage app: Overview, Peak, Input, Research, Data health.

## Context (read before starting)

- `app/streamlit_app.py` (209 lines) has pages: Where we are, What I think and why, Explore a route, Every decision, Run pipeline.
- `tests/test_app.py` tests the app.

## Steps

1. Move to `app/Home.py` plus `app/pages/1_Overview.py`, `2_Peak.py`, `3_Input.py`, `4_Research.py`, `5_Data_health.py`, `6_Decisions.py`. Keep the Run pipeline buttons on Data health.
2. Peak page: brief, conditions summary, 72 h weather chart, exposure table with evidence, official forecast link, data age banner.
3. Every page footer: wording disclaimer and Avalanche Canada link.
4. All queries through functions in `src/`, not raw SQL in pages.

## Acceptance criteria

- [ ] `uv run streamlit run app/Home.py` starts with an empty database and shows guidance, not a traceback.
- [ ] App tests (Streamlit AppTest) load every page with a fixture database.
- [ ] Wording test covers `app/`.
- [ ] `uv run pytest -q` passes; `tests/test_wording.py` passes.
- [ ] Decisions recorded in `docs/decisions.md`; `docs/architecture.md` updated if a table, package or command was added.

## Verify

```bash
uv run pytest -q tests/test_app.py tests/test_wording.py
uv run streamlit run app/Home.py
uv run pytest -q
```

## Out of scope

- Public hosting (upgrade v4).

## Needs McKinley

None.

## Teach after

- How Streamlit reruns a script on every click.
