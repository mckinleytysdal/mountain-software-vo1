# P4-04: Cross-peak and cross-region comparison

Status: see `tasks/backlog.md` · Size: S · Depends on: P4-01

## Goal

Compare all peaks and regions for one as-of time in one table, to see where the data points to more wind transport or new snow.

## Context (read before starting)

- Uses `conditions/summary.py`.

## Steps

1. `conditions/compare.py::compare(conn, as_of_utc) -> list[row]` with one row per peak: region, snowfall 72 h, transport hours, prevailing wind, data age, official forecast issue time.
2. CLI: `mountain conditions compare --as-of ...` (table and `--json`).

## Acceptance criteria

- [ ] Every peak appears even with missing data (marked).
- [ ] Sorted by region then peak, never by a 'score' that reads like a ranking of conditions.
- [ ] `uv run pytest -q` passes; `tests/test_wording.py` passes.
- [ ] Decisions recorded in `docs/decisions.md`; `docs/architecture.md` updated if a table, package or command was added.

## Verify

```bash
uv run pytest -q tests/test_conditions_compare.py
uv run pytest -q
```

## Out of scope

- Maps (P5-02).

## Needs McKinley

None.

## Teach after

- Comparing like with like: why data age matters in a comparison.
