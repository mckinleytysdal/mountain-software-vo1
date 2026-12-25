# P6-08: Topo map with every terrain cell scored

Status: see `tasks/backlog.md` · Size: L · Depends on: P6-07b, P5-04

## Goal

A 3D topographic map of each peak where B0 and M1 are computed for every 30 m DEM cell, not only
the 49 summit-grid points. It shows the last 72 h, the forecast hours ahead, and a wind compass
that answers "which ground is sheltered if the wind comes from here?". First piece of the
stand-alone frontend: the same page works inside Streamlit and as one HTML file.

## Context (read before starting)

- `exposure/index.py` (B0, M1, blend, no look-ahead), `terrain/features.py` (Sx), `terrain/pipeline.py`
- `viewer/route_map.py` (palette and danger-scale check), D22, D75, D79, backlog Ideas "Topo map"

## Steps

1. `terrain/surface.py`: Sx for the whole DEM window, equal to the scalar `features.sx`.
2. `exposure/surface.py`: B0 and M1 per cell for any window, equal to the scalar `score_point`.
3. `viewer/topo_map.py` and `viewer/topo_map.html`: payload and page.
4. `app/pages/8_Topo_map.py` and `mountain topo export`.

## Acceptance criteria

- [x] Whole-window Sx, B0 and M1 match the scalar code at sampled cells.
- [x] A forecast window uses only runs published by the as-of time.
- [x] Overlay is placed within half a cell of its true position; colours pass the danger-scale check.
- [x] Each window shows data age, hours covered, how many hours had transport wind, and the official forecast link.
- [ ] `uv run pytest -q` passes; `tests/test_wording.py` passes.
- [x] Decisions recorded in `docs/decisions.md`; `docs/architecture.md` updated.

## Verify

```bash
uv run pytest -q tests/test_topo_map.py
uv run mountain topo export --peak athabasca --out data/processed/reports/athabasca-topo.html
uv run pytest -q
```

## Out of scope

- Learned weights (M2): no reviewed labels exist to fit or test them.
- Wind particles, satellite imagery, a hosted website.

## Needs McKinley

None.

## Teach after

- Vectorising a ray search; ranks versus amounts; why a forecast window is not a verified result.
