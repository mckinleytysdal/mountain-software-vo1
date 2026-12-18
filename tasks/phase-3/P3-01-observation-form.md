# P3-01: Field observation form in the app

Status: see `tasks/backlog.md` · Size: M · Depends on: P1-02

## Goal

McKinley enters a field observation in the app instead of editing TOML by hand; the form writes a valid TOML file and loads it.

## Context (read before starting)

- `templates/field_observation.toml` lists every field; `observations/schema.py` validates (`parse_observation`, allowed values in the module constants).
- `app/streamlit_app.py` is the current single-file app.

## Steps

1. Add `observations/form.py` with a pure function `to_toml(fields: dict) -> str` and `write_observation(fields, folder) -> Path` that validates through `parse_observation` before writing.
2. Add an Input section to the app with the form: dropdowns from the schema constants, time with time zone (default America/Edmonton), optional lat/lon, `wind_effect` prominent.
3. On submit: write `data/observations/own/<date>-<peak>-<n>.toml` (git-ignored unless McKinley says otherwise), then load it with the existing store.
4. Show validation errors in plain words.

## Acceptance criteria

- [x] A form round trip (dict to TOML to `parse_observation`) keeps every field (test).
- [x] Invalid input (no time zone, unknown landform) is refused with a clear message (test).
- [x] The written file loads with `uv run mountain obs load <file>`.
- [x] `uv run pytest -q` passes; `tests/test_wording.py` passes.
- [x] Decisions recorded in `docs/decisions.md`; `docs/architecture.md` updated if a table, package or command was added.

## Verify

```bash
uv run pytest -q tests/test_observation_form.py
uv run streamlit run app/streamlit_app.py   # check the form by hand
uv run pytest -q
```

## Out of scope

- Photo upload.
- Mobile layout polish.

## Needs McKinley

- Should own observation files be committed (public) or kept local? Default: local, git-ignored.

## Teach after

- How validation protects the dataset.
- TOML in plain words.
