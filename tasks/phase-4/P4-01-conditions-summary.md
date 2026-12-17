# P4-01: Conditions summary per peak

Status: see `tasks/backlog.md` · Size: M · Depends on: P1-02, P2-01

## Goal

A pure function that, for one peak and an as-of time, summarises the recent weather and exposure facts with no look-ahead.

## Context (read before starting)

- `exposure/index.py::best_available_weather` already applies the publication lag (D32) and the hybrid wind (D43). Reuse it.
- `viewer/data.py::window_weather` reads a 72 h window.

## Steps

1. Create `conditions/summary.py` with `summarise(conn, peak_id, as_of_utc) -> ConditionsSummary` holding: snowfall 24 h / 72 h / 7 d (cm), max and mean ridge-top wind with prevailing direction (circular mean), hours above the transport threshold, temperature min and max at summit height, newest run used and data age, the top 5 points by M1 and B0 agreement, the official forecast row (title, issue time, link) if any, and a list of caveats (missing data, flagged rows, stitched-only data).
2. Method version `conditions-summary-v1` stored on the object.
3. CLI: `mountain conditions summary --peak <id> --as-of <time>` prints it.

## Acceptance criteria

- [ ] No value uses data published after the as-of time (test with a run published 1 h after as-of).
- [ ] Circular mean of 350 and 10 degrees is 0 (test).
- [ ] Missing weather gives caveats, not exceptions.
- [ ] Works for a summit-point peak and a route peak.
- [ ] `uv run pytest -q` passes; `tests/test_wording.py` passes.
- [ ] Decisions recorded in `docs/decisions.md`; `docs/architecture.md` updated if a table, package or command was added.

## Verify

```bash
uv run pytest -q tests/test_conditions_summary.py
uv run mountain conditions summary --peak victoria_north --as-of 2026-11-09T18:00Z
uv run pytest -q
```

## Out of scope

- Plain-language text (P4-02).

## Needs McKinley

None.

## Teach after

- Look-ahead bias with a climbing example (using tomorrow's report to plan today).
- Circular statistics for wind direction.
