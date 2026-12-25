# P1-04: Daily run script (Windows and Mini PC)

Status: see `tasks/backlog.md` · Size: S · Depends on: P1-03

## Goal

One command that runs every collector in order and logs results, ready for Windows Task Scheduler or the Mini PC, but not switched on.

## Context (read before starting)

- `docs/minipc-setup.md` describes a systemd timer for Linux.
- McKinley's PC runs Windows; uv is at `%USERPROFILE%\.uv\bin`, which may not be on PATH.

## Steps

1. Add `mountain daily` to the CLI: runs weather collect, then (once built) AvCan forecasts and MIN, each guarded so one failing source does not stop the others. Each writes a `source_runs` row.
2. Add `scripts/daily.ps1` that changes to the repo folder and runs `uv run mountain daily`, appending to `data/logs/daily.log` (git-ignored).
3. Update `docs/minipc-setup.md` with Windows Task Scheduler steps (every 6 hours) and the Linux timer. Say clearly the schedule is off until McKinley turns it on.

## Acceptance criteria

- [x] `mountain daily` with all sources faked runs every step and exits 0; with one source failing it still runs the rest and exits non-zero.
- [x] `data/logs/` is git-ignored (hygiene test).
- [x] No schedule is created by any code.
- [x] `uv run pytest -q` passes; `tests/test_wording.py` passes.
- [x] Decisions recorded in `docs/decisions.md`; `docs/architecture.md` updated if a table, package or command was added.

## Verify

```bash
uv run pytest -q tests/test_daily.py tests/test_repo_hygiene.py
uv run mountain daily --dry-run
uv run pytest -q
```

## Out of scope

- Turning the schedule on (McKinley's call).

## Needs McKinley

- Turn the schedule on: on the Windows PC now, or wait for the Mini PC?

## Teach after

- What a scheduler does and why each source is guarded separately.
