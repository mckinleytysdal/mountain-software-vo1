# Roadmap: v1 phases and upgrade timeline

v1 is a simplified model with many features: data aggregation, user input and
interpretation across a few peaks and regions (`SPEC.md`). Advanced methods wait for the
upgrades. Dates are targets, not promises; the 2026-27 winter is the main chance to collect
field labels, so input features (Phase 3) come before the season peaks.

## v1 phases

| Phase | Theme | Tasks | Target | Exit check |
|---|---|---|---|---|
| 0 | Prototype 0 (done) | Modules 1-5 | done 2026-11 | `docs/status.md` |
| 1 | Foundation: catalogue, data health, daily run | P1-01 .. P1-04 | early Jan 2027 | `mountain status` shows every peak; daily script runs once by hand |
| 2 | Aggregation: Avalanche Canada forecasts and MIN | P2-01 .. P2-03 | mid Jan 2027 | forecasts and MIN reports for 3 regions in the DB from fixtures and one live run on McKinley's PC |
| 3 | Input: observation form, MIN label review, add a route, report links | P3-01 .. P3-04 | late Jan 2027 | an observation and a reviewed MIN label entered from the app land in the DB |
| 4 | Interpretation: conditions summary, brief, B0 vs M1 scoring, cross-peak view | P4-01 .. P4-04 | Feb 2027 | brief for every peak; scoring report (or "not enough labels") in `docs/research-log/` |
| 5 | App v1 and portfolio | P5-01 .. P5-03 | Mar 2027 | multipage app; README with screenshots; v1 tag |

Each phase ends with a teach-after session and a learning-log note.

### Why this order

- Phase 1 first: every later feature needs to know which peaks exist and whether their data
  is fresh.
- Phase 2 before 3: label review needs MIN data in the database.
- Phase 3 before 4: the scoring harness is only meaningful with labels, and labels come from
  the winter season.
- Phase 5 last: the app pages are thin wrappers over functions built and tested earlier.

## Upgrade timeline (after v1)

| Version | Theme | Main items | Rough target |
|---|---|---|---|
| v1.5 | More coverage | 10 to 15 peaks; Sentinel-2 snow cover (NDSI) per peak; Previous Runs API for forecast lead-time error; SQLite backups | spring 2027 |
| v2 | Smarter inputs | LLM extraction of trip reports into structured observations, with a labelled test set and precision/recall; M2 with learned weights from labels; 3D terrain viewer with verified own GPX tracks | summer 2027 |
| v3 | Terrain-aware weather | elevation correction and lapse rates; regression-kriging against stations; forecast calibration; uncertainty intervals; geographic holdouts across all peaks | fall 2027 |
| v4 | Public platform | map-based public website; all 58 peaks over 11,000 ft; Avalanche Canada written permission before showing any of their content publicly | winter 2027-28 |
| v5 | Advanced research | Bayesian updating of conditions from new reports; observation relevance weighting; physics-informed ML; a conditions agent that explains a peak with evidence | 2028 |

Rules that never change across versions: the wording rules, decision support only, raw data
kept out of the public repo, observed / forecast / model-inferred / official kept visibly
separate.

## How to move an upgrade item into work

McKinley decides. Then: add a task brief under `tasks/` from `tasks/TEMPLATE.md`, add it to
`tasks/backlog.md`, and record the decision in `docs/decisions.md`.
