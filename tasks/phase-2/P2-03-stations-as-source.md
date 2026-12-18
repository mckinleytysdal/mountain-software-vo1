# P2-03: Ridge-top stations as a regular source

Status: see `tasks/backlog.md` · Size: S · Depends on: P1-03

## Goal

Make the Avalanche Canada ridge-top stations a routine source (collected daily and shown in status), not only a one-off model check.

## Context (read before starting)

- `src/mountain_software/validation/stations.py` already fetches and compares; `docs/stations.md` has results.
- Raw station data is never committed (D42).

## Steps

1. Add `mountain stations collect` (last 7 days, upsert into `station_obs`).
2. Hook it into `mountain daily` and `source_runs`.
3. Add station freshness to `mountain status`.

## Acceptance criteria

- [x] Rerun adds no duplicates.
- [x] Status shows the newest station time per station.
- [x] Existing station tests pass.
- [x] `uv run pytest -q` passes; `tests/test_wording.py` passes.
- [x] Decisions recorded in `docs/decisions.md`; `docs/architecture.md` updated if a table, package or command was added.

## Verify

```bash
uv run pytest -q tests/test_stations.py tests/test_daily.py
uv run pytest -q
```

## Out of scope

- Using stations to correct model wind (upgrade v3).

## Needs McKinley

None.

## Teach after

- Model data vs measured data, and why both matter.
