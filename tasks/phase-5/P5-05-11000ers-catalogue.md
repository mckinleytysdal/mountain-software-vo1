# P5-05: The 11,000ers catalogue

Status: see `tasks/backlog.md` · Size: M · Depends on: P5-04

## Goal

Load every 11,000er as a summit-point peak, with weather, terrain and B0/M1 exposure, so the
app covers all of them and the terrain between them (D76).

## Context (read before starting)

- P1-02 summit-point peaks (`catalogue/peaks.py`), P5-04 summit-grid scoring (D73).
- The peak list is McKinley's own 11,000ers site (WordPress.com, read through its connector or
  public pages; facts only: name and the link to his page). Coordinates and official names
  come from the Canadian Geographical Names Database (CGNDB, Open Government Licence) and
  are checked against the MRDEM-30 high point near each summit.

## Steps

1. Build `data/peaks/11000ers.toml`: peak id, name, CGNDB id, summit lat/lon, published
   elevation, region (nearest of the existing regions, or a new region per forecast area),
   link to McKinley's page. Record source and retrieval date per row.
2. Check each summit: the DEM high point within 300 m, elevation difference reported; flag
   peaks whose CGNDB point is off.
3. Load with `mountain routes load` (summit grids), then weather cells, terrain, exposure.
4. Overview and Peak pages list all peaks; the map shows every summit grid.
5. Measure run time and API calls for one daily round across all peaks; keep Open-Meteo use
   within its free-tier limits (batch cells).

## Acceptance criteria

- [x] Every 11,000er on McKinley's list has a row with source and retrieval date (test checks
      the file: unique ids, coordinates inside the Rockies box, elevation over 3,353 m).
- [x] Peaks whose CGNDB point and DEM high point disagree by more than 300 m are listed.
- [x] `mountain status` shows every peak; the app loads with all of them (AppTest).
- [x] One daily round's API call count is recorded in `docs/decisions.md`.
- [x] `uv run pytest -q` passes; `tests/test_wording.py` passes.

## Needs McKinley

- Merge the v1 branches first (or say to build on top of the stack).
