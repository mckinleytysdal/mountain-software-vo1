# P1-01: `mountain status`: data coverage and freshness

Status: see `tasks/backlog.md` · Size: M · Depends on: none

## Goal

One command that shows, per region, peak and route, what data exists, how fresh it is and what is missing, so every later task (and McKinley) can see the state of the database at a glance.

## Context (read before starting)

- `src/mountain_software/viewer/data.py` already has `routes_summary`, `weather_summary`, `observations_summary`, `status_checks`: reuse them, do not duplicate SQL.
- `src/mountain_software/cli.py` for the sub-command pattern.
- Tables: `routes`, `route_points`, `route_point_cells`, `forecast_snapshots`, `terrain_features`, `exposure_scores`, `observations`, `station_obs`.

## Steps

1. Create `src/mountain_software/health/__init__.py` and `health/coverage.py` with a pure function `coverage(conn, now_utc) -> list[CoverageRow]` (one row per route: region, peak, route, route points, cells, newest forecast valid time, newest issue time, data age in hours, terrain rows, exposure runs, observations, labelled observations).
2. Add `mountain status` to the CLI: prints a fixed-width table; `--json` prints JSON.
3. Mark a row `stale` when the newest single-run issue time is older than 36 h, `missing` when a route has no cells or no terrain.
4. Tests with a small in-memory database built through `db.MIGRATIONS` and hand-inserted rows.

## Acceptance criteria

- [x] `uv run mountain status` runs on an empty database and prints `no routes loaded` instead of failing.
- [x] With fixture rows, data age, stale and missing flags are correct (tests for each).
- [x] `--json` output parses with `json.loads` and has one object per route.
- [x] No new dependency.
- [x] `uv run pytest -q` passes; `tests/test_wording.py` passes.
- [x] Decisions recorded in `docs/decisions.md`; `docs/architecture.md` updated if a table, package or command was added.

## Verify

```bash
uv run pytest -q tests/test_health.py
uv run mountain status
uv run pytest -q
```

## Out of scope

- Quality flags on individual weather values (P1-03).
- App page (P5-01 uses this function).

## Needs McKinley

None.

## Teach after

- What 'data age' means and why issue time, not valid time, decides freshness.
- Pure functions vs functions that touch the database.
