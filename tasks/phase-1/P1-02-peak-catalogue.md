# P1-02: Peak catalogue and summit-point peaks

Status: see `tasks/backlog.md` · Size: M · Depends on: P1-01

## Goal

Let a peak exist in the database without a GPX track (summit point plus a small sample grid), so v1 can grow to about 2 peaks per region without needing third-party tracks.

## Context (read before starting)

- Regions and peaks are already defined in `data/routes/manifest.toml` and loaded by `src/mountain_software/routes.py`.
- Weather cell discovery (`weather/collector.py::discover_cells`) and terrain (`terrain/pipeline.py`) work on route points today.
- SPEC.md section 3: target about 6 peaks.

## Steps

1. Add an optional `summit_lat`, `summit_lon` and `sample_radius_m` (default 1500) to `[[peaks]]` in the manifest. Fill summit points for the 4 existing peaks.
2. Create a migration for `peak_points` (peak_id, point_id, lat, lon, ring) and generate points: the summit plus rings every 250 m out to the radius, 8 bearings per ring.
3. Extend cell discovery and terrain compute so they also process `peak_points` (same functions, a second point source). Keep route behaviour unchanged.
4. Document in `docs/decisions.md` how the grid was chosen.
5. Add the candidate extra peaks to `docs/needs-from-mckinley.md` (see Needs McKinley).

## Acceptance criteria

- [x] Existing route tests pass unchanged.
- [x] A peak with only a summit point gets peak points, weather cells and terrain features from fixtures.
- [x] Rerunning the load makes no duplicate rows.
- [x] `mountain status` lists summit-point peaks.
- [x] `uv run pytest -q` passes; `tests/test_wording.py` passes.
- [x] Decisions recorded in `docs/decisions.md`; `docs/architecture.md` updated if a table, package or command was added.

## Verify

```bash
uv run pytest -q tests/test_catalogue.py
uv run mountain routes load
uv run mountain status
uv run pytest -q
```

## Out of scope

- Adding the new peaks' real data (needs McKinley's pick).
- Mountain-wide grids beyond the radius.

## Needs McKinley

- Which extra peaks (up to 2 per region)? Suggestion: Mount Andromeda near the Icefield, Mount Lefroy or Mount Temple near Lake Louise, Mount Joffre or Mount French near Burstall. Build the feature with the 4 existing peaks; add new ones once chosen.

## Teach after

- Why a grid of points around a summit stands in for a route.
- What a database migration is and why old ones are never edited.
