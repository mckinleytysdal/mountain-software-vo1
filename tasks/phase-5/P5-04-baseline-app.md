# P5-04: Baseline app on live data, every peak scored

Status: see `tasks/backlog.md` · Size: M · Depends on: P5-02

## Goal

The local app works end to end on today's data, and every v1 peak shows exposure results
(SPEC.md section 6, check 3), including peaks whose route tracks are not on this computer.

## Context (read before starting)

- `mountain status` on 2026-12-18: newest single run issued 2026-10-10; summit grids had no
  terrain features; only North Victoria had a route (third-party GPX files are not on this PC).
- `terrain/pipeline.py::peak_terrain` stored features but no Sx; `exposure/index.py` scored routes only.

## Steps

1. Refresh live data: `mountain weather cells`, `weather collect`, a 4-day single-run backfill
   per region, `terrain compute` for the summit grids, `mountain daily`.
2. Sx for summit-grid points; `peak_exposure` scores a summit grid exactly like a route
   (migration 14: `peak_point_sx`, `peak_exposure_scores`).
3. `mountain exposure run --peak`, `mountain exposure all`; `mountain daily` scores every route
   and summit grid after the collectors.
4. Conditions summary, brief, compare, the Peak page table and the map use summit-grid runs.
5. Overview and Peak pages open at now when data is fresh, else at the newest hour with weather.

## Acceptance criteria

- [x] Every peak shows a summary, a brief with an exposure sentence, ranked map points and the official forecast link on live data.
- [x] Summit-grid scoring has no look-ahead (test) and stores apart from route results (test).
- [x] `uv run pytest -q` passes; `tests/test_wording.py` passes.
- [x] Decisions recorded in `docs/decisions.md`; `docs/architecture.md` updated.

## Verify

```bash
uv run pytest -q tests/test_peak_exposure.py
uv run mountain exposure all
uv run mountain conditions compare
uv run pytest -q
```

## Needs McKinley

None.
