# P2-01: Avalanche Canada forecasts and areas

Status: see `tasks/backlog.md` · Size: L · Depends on: P1-03

## Goal

Store the current official Avalanche Canada forecast for each peak's forecast area, with issue time, validity and link, so every interpretation can show the official forecast next to our output.

## Context (read before starting)

- `docs/avalanche-canada-api.md` lists endpoints (`/forecasts/en/products`, `/forecasts/en/areas`, `/forecasts/en/metadata`) and the field names seen on 2026-12-03.
- `api.avalanche.ca` is blocked from cloud sessions. Fixtures must come from McKinley's PC.
- Terms: reading for research and linking is fine; republishing forecast text or ratings publicly needs written permission.

## Steps

1. Create `src/mountain_software/avcan/` with `client.py` (fetch with an injectable `fetch_json`), `forecasts.py` (parse, store), `areas.py` (store GeoJSON, point-in-polygon in pure Python, no new dependency unless justified).
2. Migration: `avcan_areas`, `avcan_forecasts` (area_id, date_issued_utc, valid_until_utc, title, url, raw_path, fetched_utc; unique on area_id + date_issued_utc), `peak_forecast_areas`.
3. Save raw responses to `data/raw/avcan/` (git-ignored).
4. CLI: `mountain avcan forecasts` (fetch + store + map peaks to areas).
5. Add a helper script `scripts/capture_avcan_fixtures.py` that McKinley runs on his PC to save trimmed fixtures into `tests/fixtures/avcan/` (keeps 1 product per study area and the 3 area polygons, strips everything else).
6. Until real fixtures exist, write tests against a hand-made fixture that follows the documented field names, and mark the real-field check as a `Needs McKinley` item.

## Acceptance criteria

- [x] Each of the 4 peaks maps to the forecast area listed in `docs/avalanche-canada-api.md`.
- [x] Issue and valid times are stored in UTC as separate fields.
- [x] Rerun adds no duplicate rows.
- [x] Nothing from Avalanche Canada is committed except the trimmed test fixtures.
- [x] Tests use no network.
- [x] `uv run pytest -q` passes; `tests/test_wording.py` passes.
- [x] Decisions recorded in `docs/decisions.md`; `docs/architecture.md` updated if a table, package or command was added.

## Verify

```bash
uv run pytest -q tests/test_avcan_forecasts.py
uv run mountain avcan forecasts   # on McKinley's PC only
uv run pytest -q
```

## Out of scope

- Danger ratings in the app (show only as Avalanche Canada's, with link, in P5).
- Historical forecast archive.

## Needs McKinley

- Run `uv run python scripts/capture_avcan_fixtures.py` on the Windows PC and commit the trimmed fixtures.

## Teach after

- Point-in-polygon in plain words.
- Why the official forecast is shown beside, never merged into, our output.
