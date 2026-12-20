# P6-07b: Meteogram, hour slider and temperature profile

Status: see `tasks/backlog.md` · Size: S · Depends on: P6-07a

## Goal

The next three items from the Windy review (`docs/research-log/2026-12-18-windy-review.md`),
built on the four-model summit data from P6-07a: a 48 h meteogram with freezing level in metres
against the summit, an hour slider, and a sounding-style temperature profile (D82).

## Steps

1. `multimodel.meteogram_rows`: per hour and model, values at summit height, freezing level,
   hourly and running-total snowfall.
2. `multimodel.freezing_gaps`: one sentence on how many model-hours have the freezing level out
   of the models' range, instead of a note per hour.
3. `multimodel.profile`: temperature and wind on each pressure level, per model, at one hour.
4. Peak page: freezing level against a dashed summit line (only when any is known), running
   snowfall per model, an hour slider with a table of every model at that hour, and the
   temperature profile with the summit and 0 C marked.

## Acceptance criteria

- [ ] Offline tests: snowfall totals per model, profile levels, the freezing sentence, and the
      Peak page with a fake multi-model fetch (slider moves, no exception).
- [ ] Live Peak page shows the meteogram, slider and profile for a catalogue peak.
- [ ] `uv run pytest -q` passes; wording test passes.

## Verify

```powershell
uv run pytest -q tests/test_multimodel.py tests/test_app.py
uv run streamlit run app/Home.py   # Peak page, any 11,000er
uv run pytest -q
```

## Not in scope

Animated wind particles (needs a map-library decision; see the backlog's Ideas), model
snow depth, and slope-scale downscaling.
