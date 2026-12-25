# Status

v1 work is tracked in [`tasks/backlog.md`](../tasks/backlog.md); v1 done checks are in
`SPEC.md` section 6. The tables below are the Prototype 0 checks (archived spec:
[`spec/prototype-0.md`](spec/prototype-0.md)).

## v1 progress (updated 2026-12-25)

| Phase | State | How checked |
|---|---|---|
| 1 Foundation (P1-01 to P1-04) | Done | `uv run pytest -q`; `mountain status`, `mountain daily --dry-run` run live |
| 2 Aggregation (P2-01 to P2-03) | Done | `uv run pytest -q` (261 passed, 3 skipped); live on the Windows PC: `mountain avcan forecasts` (3 peaks mapped), `mountain avcan min` (161 reports Dec 2025 to Feb 2026), `mountain stations collect` (3 stations), each rerun adds no rows |
| 3 Input (P3-01 to P3-04) | Done | `uv run pytest -q` (335 passed, 3 skipped); forms checked in the app; `mountain labels propose` live: 165 candidates from 93 MIN reports |
| 4 Interpretation (P4-01 to P4-04) | Done | `uv run pytest -q`; `mountain conditions summary/brief/compare` and `mountain evaluate` run live (not enough labels yet: 0) |
| 5 App and release (P5-01 to P5-05) | Done | `uv run pytest -q`; every page loaded by AppTest on an empty and a fixture database; Peak page and map checked in the browser; README links test; overview PDF rebuilt |
| Always-on service and data (P6-11 to P6-16) | Built and installed on the Windows PC 2026-12-25; the 24 h run is not finished | 17 min trial: all 13 jobs ok; 49 HRDPS hours for the whole range stored; 214 satellite scenes for 52 peaks; website viewed in a browser; `MountainSoftwareService` running from Task Scheduler |

## v1 done checks (SPEC.md section 6), 2026-12-18

| Check | Status | How checked |
|---|---|---|
| Every task in Phases 1 to 5 done or moved to an upgrade | Passed: 16 of 16 done | `tasks/backlog.md` |
| `uv sync --locked --group app` and `uv run pytest -q` pass on a clean checkout and in CI | Clean checkout: passed. CI: not yet checked | fresh `git clone` of the P5-03 branch into a temporary folder on Windows, then both commands. CI runs on pull requests and `main`; the v1 branches are not pushed yet |
| The app shows every v1 peak with a conditions summary, a brief, exposure results and the official forecast link | Passed (2026-12-18, P5-04) | Live data refreshed and `mountain daily` run; Peak page for all three peaks checked in the browser: summary, brief with an exposure sentence, ranked summit-grid points on the map, official forecast link. Athabasca and Sir Douglas results come from their summit grids (their route tracks are not on this PC) |
| The scoring harness runs and reports a result or "not enough labels", with the label count | Passed: "not enough labels (0)" | `uv run mountain evaluate`, note in `docs/research-log/2026-12-18-b0-vs-m1.md` |
| Each phase has a learning-log entry (teach-after) | Not yet | `docs/learning-log/` has only its README; entries are written when McKinley asks for each session |

`mountain daily` now runs all four collectors. It is still not scheduled (`docs/minipc-setup.md`).

## Prototype 0 status

Updated 2026-11-19. "Passed" means checked by a command that was run; the
command is named.

## Module 1 acceptance checks

| Check | Status | How checked |
|---|---|---|
| Runs from a clean checkout with `uv sync` and `uv run pytest` | Passed | full suite, all real-data tests skip cleanly |
| Every loaded track has a `route_sources` row | Passed | `tests/test_routes.py` |
| North Victoria thinning gives ~24.97 km vs 33.0 km raw | Passed: 32.99 km raw, 24.96 km thinned | `tests/test_realdata.py` |
| Silverhorn 10.49 km / +1,598 m; Sir Douglas 13.99 km; FHR 20.91 km | Passed (Silverhorn point count not reproducible, D45) | `tests/test_realdata.py` |
| Route points about 250 m apart | Passed | synthetic tests; live North Victoria (98 points) |
| No third-party GPX tracked by git | Passed | `tests/test_repo_hygiene.py` |

## Module 2 acceptance checks

| Check | Status | How checked |
|---|---|---|
| Each unique cell fetched once, with a `cell_id` | Passed | tests; live: Icefield 2, Lake Louise 5, Burstall 9 cells |
| Issue and valid time separate | Passed | schema CHECK constraints + tests |
| Raw responses in git-ignored `data/raw/` | Passed | tests; hygiene test |
| Twice = no duplicates | Passed | tests; live rerun made 0 API calls |
| Tests for missing values, duplicates, wrong units, bad timestamps, no network | Passed | `tests/test_weather_parse.py`, `tests/test_weather_collector.py` |
| Backfill windows 30/30/90 days and the two dates; issue-time limits documented | Passed: all windows ran live on 2026-11-19; Silverhorn date has stitched values only (documented) | live run |
| Daily schedule not switched on | Passed | nothing scheduled; see `docs/minipc-setup.md` |

## Prototype 0 "done" criteria

| Criterion | Status |
|---|---|
| Collector run for 30 consecutive days across 3 regions (or backfilled equivalent) | Passed by backfill: 30 / 30 / 90 days |
| Tests pass | Passed |
| One peak's terrain classes and exposure index produced reproducibly | North Victoria: landform map and M1/B0 run, from the repo commands plus the local track copy |
| At least 10 field observations in the database | Draft observations from trip reports exist (low confidence, need review); no new field observations yet |

## Beyond the checklist

- Model wind checked against three stations on their own cells (`docs/stations.md`).
- 77 draft observations from the trip reports, all needing review, none with a wind-effect label.
