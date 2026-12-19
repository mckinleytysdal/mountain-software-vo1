# P6-07a: Four models at summit height

Status: see `tasks/backlog.md` · Size: S · Depends on: P5-05

## Goal

The core of what meteoblue's multimodel view and Mountain-Forecast's summit tables show,
rebuilt from open data: temperature, wind and freezing level at each summit's height from
ECMWF IFS, GFS, ICON and GEM side by side, so model disagreement is visible (D78, D79).

## Steps

1. Fetch the four models on the 850, 700, 600 and 500 hPa levels at every summit through
   Open-Meteo, 10 peaks per request, raw responses kept; one source run per fetch.
2. Interpolate to any height between the levels (temperature linear, wind through u and v);
   freezing level from each model's profile.
3. `mountain weather summit-models` (fetch) and `mountain weather summit --peak X [--elev M]`
   (table with min to max across models); a step in `mountain daily`.
4. Peak page: wind and temperature at summit height, one line per model.

## Acceptance criteria

- [x] Tests: interpolation in height, wind direction across north, freezing level in and out of
      range, batching, read-back table, CLI. Offline.
- [x] A live fetch stores all 52 summits in 6 requests; the Peak page shows the four lines.
- [x] `uv run pytest -q` passes.

## Verify

```powershell
uv run pytest -q tests/test_multimodel.py
uv run mountain weather summit-models
uv run mountain weather summit --peak robson
uv run pytest -q
```

## Not in scope

Downscaling to slopes, a time slider, wind particles (rest of P6-07), scoring models against
station measurements (a later research question).
