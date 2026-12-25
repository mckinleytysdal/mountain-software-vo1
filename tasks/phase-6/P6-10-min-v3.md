# P6-10: MIN reports from the current Avalanche Canada endpoint

Status: see `tasks/backlog.md` · Size: S · Depends on: P2-02

## Goal

On 2026-12-24 the MIN collector had stored nothing for the 2026-27 season and reported `ok` each time.
Avalanche Canada rebuilt its trip report on 2026-10-22; new reports are only in `/min/submissions`.

## Acceptance criteria

- [x] Reads data schemas 1 (to October 2026) and 3 (since) from the current endpoint.
- [x] An empty winter week is an error, so a silent source shows in `mountain status`.
- [x] Wind loading and wind slab tick boxes propose labels; a person still reviews every one.
- [x] An edited report is stored again; a rerun adds no rows.
- [x] `uv run pytest -q` passes.

## Verify

```bash
uv run pytest -q tests/test_min.py tests/test_labels.py
uv run mountain avcan min --since 2026-12-01
```

## Needs McKinley

Review label candidates in the app (page Review labels).
