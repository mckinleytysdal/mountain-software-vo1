# P1-03: Source registry, run log and quality flags

Status: see `tasks/backlog.md` · Size: M · Depends on: P1-01

## Goal

Every data source is listed with licence and terms, every collector run is logged, and suspicious weather values are flagged instead of silently stored.

## Context (read before starting)

- `weather_fetches` already logs Open-Meteo calls; generalise, do not replace.
- Units are already checked on every response (D15).

## Steps

1. Migration: `data_sources` (source_id, name, url, licence, terms_note) seeded with Open-Meteo, MRDEM-30, AvCan stations, AvCan forecasts, MIN, own observations; `source_runs` (source_id, started_utc, finished_utc, rows_written, status, message).
2. Wrap the weather collector and backfill so each run writes one `source_runs` row (status ok, partial, failed).
3. Add `quality_flag` to `forecast_snapshots` (migration, default NULL) and a range check: wind speed < 0 or > 250 km/h, temperature outside -60..+40 C, snowfall < 0, direction outside 0..360. Flag; never drop.
4. Show source last-run time and flagged-row counts in `mountain status`.

## Acceptance criteria

- [ ] Every seeded source has licence and terms text.
- [ ] A collector run writes exactly one `source_runs` row, including on failure (test with a fake fetch that raises).
- [ ] Out-of-range fixture values are stored with a flag and counted in status.
- [ ] Existing weather tests pass unchanged.
- [ ] `uv run pytest -q` passes; `tests/test_wording.py` passes.
- [ ] Decisions recorded in `docs/decisions.md`; `docs/architecture.md` updated if a table, package or command was added.

## Verify

```bash
uv run pytest -q tests/test_sources.py tests/test_weather_collector.py
uv run pytest -q
```

## Out of scope

- Statistical outlier detection (upgrade v3).

## Needs McKinley

None.

## Teach after

- Why we flag bad data instead of deleting it.
- What a licence and terms note protect against in a public repo.
