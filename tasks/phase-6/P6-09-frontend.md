# P6-09: A basic frontend, with the scores plotted against the terrain

Status: see `tasks/backlog.md` · Size: M · Depends on: P6-08

## Goal

McKinley (2026-12-24): "plot it against topographical data and make a basic frontend showing it". A small
website with every peak on one page, a 3D topo map page for each, and the wind-loading scores plotted
against aspect, elevation and slope angle.

## Steps

1. Plots on the topo map page: the share of each aspect, elevation band and slope band that lies in the
   highest fifth, against the 20% that no effect would give. They follow the chosen hours and the compass.
2. `viewer/site.py` and `viewer/site_index.html`: the start page, a sortable list beside a topo map.
3. `mountain site build`.

## Acceptance criteria

- [x] The start page lists every placed peak; one without data shows the reason.
- [x] Each page shows data age, forecast tags, the disclaimer and the official forecast link.
- [x] The plotted shares equal a separate Python calculation.
- [x] Works on a phone width and when opened as a file.
- [x] `uv run pytest -q` passes; `tests/test_wording.py` passes.

## Verify

```bash
uv run pytest -q tests/test_site.py
uv run mountain site build
```

## Out of scope

- Hosting it on the internet, accounts, entering observations (the Streamlit app does that).

## Needs McKinley

None to build it. Publishing it needs a yes: peak pages hold report titles, dates and links.

## Teach after

- Shares against a base rate; why a pattern in M1 is a property of the formula, not evidence about snow.
