# Mountain Software: v1 Spec

Version: v1, written 2026-12-17. Replaces the Prototype 0 spec, which is archived at
[`docs/spec/prototype-0.md`](docs/spec/prototype-0.md) and still holds the route facts,
data rules and acceptance history. Prototype 0 is complete (see [`docs/status.md`](docs/status.md)).

This file is the source of truth for **what** v1 is. [`docs/roadmap.md`](docs/roadmap.md)
says **when**, [`docs/architecture.md`](docs/architecture.md) says **how**, and
[`tasks/backlog.md`](tasks/backlog.md) is the ordered list of work.

## 1. What v1 is

A simplified but feature-rich conditions research app for a few Canadian Rockies peaks in
three regions. It does three things:

1. **Aggregate data.** Pull and store weather model data, ridge-top station data, Avalanche
   Canada forecasts and Mountain Information Network (MIN) reports, terrain from a DEM, and
   our own observations. Every row keeps its source, time, location and a quality flag.
2. **Take input.** Let McKinley add field observations, review MIN reports into labels, and
   add a route from a GPX file, all from the app.
3. **Interpret.** For each peak, as of a chosen time, show what the data says: recent snow,
   ridge-top wind, temperature, the relative exposure to potential wind loading (B0 and M1),
   the evidence behind it, how old the data is, how uncertain it is, and a link to the
   official Avalanche Canada forecast. Compare peaks and regions side by side.

The research question from Prototype 0 stays at the centre: does the terrain-informed index
(M1) separate wind-loaded from scoured terrain better than the aspect-only rule (B0)? v1 adds
the label pipeline and the scoring harness to answer it honestly, even with few labels.

It is evidence synthesis and research. It is never a source of go/no-go decisions, never an
official warning, and never presents model output as a verified observation.

## 2. Decisions (grill session, 2026-12-17)

| Topic | Decision |
|---|---|
| Who writes code | Claude Code or Codex builds each task end to end. After a task or phase, the agent teaches McKinley what it built and quizzes him (see `docs/learning-log/README.md`). McKinley does not hand-write the code. |
| Scope shape | v1 is a simplified model with many features and some innovation, not advanced methods. Advanced work goes into the upgrade timeline in `docs/roadmap.md`. |
| v1 centre | Data aggregation, user input, and interpretation across a few peaks and regions. |
| Peaks and regions | The 3 existing regions (Columbia Icefield, Lake Louise, Burstall) and the 4 existing routes. The catalogue may grow to about 2 peaks per region (target 6 peaks) in v1. More peaks are an upgrade. |
| Long-term vision | 58 peaks over 11,000 ft, report NLP, kriging, public website: kept in `docs/vision.md` as context. Not v1 scope. |
| Methods | Rule-based and simple statistics only in v1. No LLM calls, no kriging, no learned weights, no Bayesian updating. |
| Interface | Streamlit app (already started in `app/streamlit_app.py`), run locally on Windows. |
| PR flow | The restructure lands as a PR stacked on PR #1. |

Prototype 0 decisions D1 to D48 in [`docs/decisions.md`](docs/decisions.md) still hold
unless a later decision replaces them.

## 3. Peaks, regions and routes

| Region | Peak | Route | Track status |
|---|---|---|---|
| Columbia Icefield | Mount Athabasca | Silverhorn | third-party, git-ignored |
| Lake Louise | Mount Victoria (north peak, 3,388 m) | North Victoria | own, committed |
| Burstall | Mount Sir Douglas | West Ridge | third-party, git-ignored |
| Burstall | Mount Sir Douglas area (traverse) | French-Haig-Robertson | third-party, git-ignored |

The full facts are in `data/routes/manifest.toml` and the archived spec. Sir Douglas and FHR
always travel together in train/test splits.

New peaks in v1 may be added **without a GPX track**, as a summit point plus a sample grid
around it (task P1-02). Which extra peaks to add is McKinley's choice
(`docs/needs-from-mckinley.md`).

## 4. Data sources in v1

| Source | What | Status | Rules |
|---|---|---|---|
| Open-Meteo HRDPS (single runs + historical) | hourly model weather per cell | built | issue time and valid time stored separately; stitched data never called a forecast |
| Avalanche Canada weather stations | ridge-top wind and temperature | built as a check | raw data never committed; summary stats only |
| Avalanche Canada forecasts + areas | official forecast per area, issue and valid times | new (P2-01) | raw never committed; shown as Avalanche Canada's with link; never merged into our output |
| Avalanche Canada MIN | public field reports | new (P2-02) | store link, date, author, extracted facts; never copies of text or photos beyond a short evidence quote |
| NRCan MRDEM-30 | terrain | built | attribution includes Copernicus GLO-30 |
| Own field observations | labels | built (TOML) | `wind_effect` is the main label |
| Trip reports by others | links and extracted facts | new (P3-04) | link required; no copies |

`api.avalanche.ca` is blocked from cloud sessions. Field names for forecasts and MIN must be
checked on McKinley's PC and saved as test fixtures (scrubbed of personal data) before the
parsers are finished.

## 5. v1 features

Each feature maps to tasks in `tasks/`.

- **F1 Data health** (Phase 1): one command and one app page that show, per region and peak,
  what data exists, how fresh it is, and what is missing or flagged.
- **F2 Peak catalogue** (Phase 1): peaks and regions defined in one committed file; a peak can
  exist without a GPX track.
- **F3 Daily run** (Phase 1): one script that runs every collector, made for Windows Task
  Scheduler or the Mini PC. Not switched on until McKinley says so.
- **F4 Official context** (Phase 2): current Avalanche Canada forecast per peak, with issue
  time, validity and link.
- **F5 MIN ingestion** (Phase 2): MIN reports for the three regions, stored with location,
  observation time and link.
- **F6 Observation input** (Phase 3): a form in the app that writes a valid observation TOML
  file and loads it.
- **F7 Label review** (Phase 3): rule-based wind-loading label candidates from MIN reports,
  reviewed one by one in the app; accepted ones become observations with `source = "min"`.
- **F8 Add a route** (Phase 3): upload a GPX in the app; it goes to the git-ignored folder, gets
  a manifest entry, and loads.
- **F9 Conditions summary** (Phase 4): per peak, as of a time: snowfall (24 h, 72 h, 7 d),
  ridge-top wind speed and direction, hours above the transport threshold, temperature range,
  data age.
- **F10 Conditions brief** (Phase 4): a plain-language paragraph per peak built from templates
  (no LLM). Each sentence points to its evidence. The innovation of v1.
- **F11 B0 vs M1 scoring** (Phase 4): chronological and region-holdout evaluation with
  bootstrap uncertainty, and an honest "not enough labels" result when that is the truth.
- **F12 Cross-peak view** (Phase 4): peaks and regions side by side for one as-of time.
- **F13 App v1** (Phase 5): multipage Streamlit app: Overview, Peak, Input, Research, Data health.
- **F14 Route map** (Phase 5): route points on a terrain map coloured by relative exposure,
  with a categorical palette that does not look like the danger scale.
- **F15 Portfolio pack** (Phase 5): README, screenshots, overview PDF refreshed.

## 6. v1 done when

- Every task in Phases 1 to 5 of `tasks/backlog.md` is done or explicitly moved to an upgrade.
- `uv sync --locked --group app` and `uv run pytest -q` pass on a clean checkout and in CI.
- The app shows every v1 peak with a conditions summary, a brief, exposure results and the
  official forecast link, from the repository commands plus local data.
- The scoring harness runs and reports a result or "not enough labels", with the label count.
- Each phase has a learning-log entry (teach-after).

## 7. Hard wording rules (unchanged)

- Call the output "relative exposure to potential wind loading", never a hazard rating.
- Never write safe, unsafe, go, or no-go in any output, label, or comment.
- Every output shows evidence, data age, uncertainty, and a link to the official Avalanche
  Canada forecast.
- Do not use a colour scale that resembles the 5-level avalanche danger scale.
- A model output is never presented as an official warning or a verified observation.

`tests/test_wording.py` enforces the banned words in code and docs.

## 8. Out of scope for v1

Moved to the upgrade timeline in `docs/roadmap.md`: more than about 6 peaks, Sentinel-2 and
SAR imagery, LLM extraction of trip reports, kriging and regression-kriging, learned weights
(M2), Bayesian updating, physics-informed ML, a public website, 3D terrain viewers with
verified tracks, a conditions agent. Always out of scope: full snowpack physics, route-level
avalanche forecasting, autonomous warnings, Facebook scraping, commercial use.
