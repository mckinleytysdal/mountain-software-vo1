# P5-02: Route map coloured by relative exposure

Status: see `tasks/backlog.md` · Size: M · Depends on: P5-01

## Goal

Show route and peak points on a terrain map coloured by relative exposure, with a palette that cannot be mistaken for the avalanche danger scale.

## Context (read before starting)

- `exposure/report.py::exposure_map` makes a PNG; `viewer/` builds a static HTML viewer; D27 sets the categorical palette rules.

## Steps

1. Interactive map on the Peak page (Streamlit `st.map` or pydeck, already shipped with Streamlit; no new heavy dependency without a decision).
2. Colour by M1 rank in quintiles using a purple-blue-teal sequential palette; legend says 'relative exposure to potential wind loading (rank within this route and window)'.
3. Tooltip: point id, elevation, aspect, landform, M1, B0, data age.

## Acceptance criteria

- [ ] A test checks the palette contains no green, yellow, orange, red or black.
- [ ] Legend text matches the wording rule exactly.
- [ ] `uv run pytest -q` passes; `tests/test_wording.py` passes.
- [ ] Decisions recorded in `docs/decisions.md`; `docs/architecture.md` updated if a table, package or command was added.

## Verify

```bash
uv run pytest -q tests/test_route_map.py
uv run pytest -q
```

## Out of scope

- 3D terrain viewer (upgrade v2).

## Needs McKinley

None.

## Teach after

- Why colour choice changes how people read risk.
