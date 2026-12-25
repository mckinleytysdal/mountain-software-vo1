# Backlog

Ordered work list for v1. Agents: pick the first `todo` task whose dependencies are all `done`,
unless McKinley names one. Set it to `doing` when you start and `done` when every acceptance
criterion passes. Sizes: S about half a day, M about a day, L two or more days of agent work.

Status values: `todo`, `doing`, `blocked` (say why), `done`.


## Phase 1: Foundation

| ID | Task | Size | Depends on | Status | Brief |
|---|---|---|---|---|---|
| P1-01 | `mountain status`: data coverage and freshness | M | - | done | [brief](phase-1/P1-01-data-health-status.md) |
| P1-02 | Peak catalogue and summit-point peaks | M | P1-01 | done | [brief](phase-1/P1-02-peak-catalogue.md) |
| P1-03 | Source registry, run log and quality flags | M | P1-01 | done | [brief](phase-1/P1-03-source-registry-quality.md) |
| P1-04 | Daily run script (Windows and Mini PC) | S | P1-03 | done | [brief](phase-1/P1-04-daily-run-script.md) |

## Phase 2: Aggregation

| ID | Task | Size | Depends on | Status | Brief |
|---|---|---|---|---|---|
| P2-01 | Avalanche Canada forecasts and areas | L | P1-03 | done | [brief](phase-2/P2-01-avcan-forecasts.md) |
| P2-02 | MIN report ingestion | L | P2-01 | done | [brief](phase-2/P2-02-min-ingestion.md) |
| P2-03 | Ridge-top stations as a regular source | S | P1-03 | done | [brief](phase-2/P2-03-stations-as-source.md) |

## Phase 3: Input

| ID | Task | Size | Depends on | Status | Brief |
|---|---|---|---|---|---|
| P3-01 | Field observation form in the app | M | P1-02 | done | [brief](phase-3/P3-01-observation-form.md) |
| P3-02 | MIN wind-loading label candidates and review | L | P2-02, P3-01 | done | [brief](phase-3/P3-02-min-label-review.md) |
| P3-03 | Add a route from the app | S | P1-02 | done | [brief](phase-3/P3-03-add-route-upload.md) |
| P3-04 | Trip-report link register | S | P3-01 | done | [brief](phase-3/P3-04-report-links.md) |

## Phase 4: Interpretation

| ID | Task | Size | Depends on | Status | Brief |
|---|---|---|---|---|---|
| P4-01 | Conditions summary per peak | M | P1-02, P2-01 | done | [brief](phase-4/P4-01-conditions-summary.md) |
| P4-02 | Plain-language conditions brief (template-based) | M | P4-01 | done | [brief](phase-4/P4-02-conditions-brief.md) |
| P4-03 | B0 vs M1 scoring harness | L | P3-02 | done | [brief](phase-4/P4-03-b0-m1-scoring.md) |
| P4-04 | Cross-peak and cross-region comparison | S | P4-01 | done | [brief](phase-4/P4-04-cross-peak-view.md) |

## Phase 5: App v1 and portfolio

| ID | Task | Size | Depends on | Status | Brief |
|---|---|---|---|---|---|
| P5-01 | App v1: multipage Streamlit | L | P4-02, P4-04, P3-02 | done | [brief](phase-5/P5-01-app-multipage.md) |
| P5-02 | Route map coloured by relative exposure | M | P5-01 | done | [brief](phase-5/P5-02-route-map.md) |
| P5-03 | Portfolio pack and v1 release | S | P5-01, P5-02, P4-03 | done | [brief](phase-5/P5-03-portfolio-pack.md) |
| P5-04 | Baseline app on live data, every peak scored | M | P5-02 | done | [brief](phase-5/P5-04-baseline-app.md) |
| P5-05 | The 11,000ers catalogue | M | P5-04 | done | [brief](phase-5/P5-05-11000ers-catalogue.md) |

## Phase 6: the mountain network (planned, D76)

See [`phase-6/README.md`](phase-6/README.md): crawler framework, open-web sources, fact extraction,
search, manual capture, time-decay hypotheses, Windy-inspired views. Briefs are written before each task.

| ID | Task | Size | Depends on | Status | Brief |
|---|---|---|---|---|---|
| P6-01 | Crawler framework and the first web source (Mountain Conditions Report) | M | P5-05 | done | [brief](phase-6/P6-01-crawler.md) |
| P6-local-queue | Desktop batch scheduling | S | P1-04, P6-03 | done | [brief](phase-6/P6-local-queue.md) |
| P6-07a | Four models at summit height (meteoblue / Mountain-Forecast style, open data) | S | P5-05 | done | [brief](phase-6/P6-07a-summit-models.md) |
| P6-02 | Open-web report sources (Explor8ion first) | M | P6-01 | done | [brief](phase-6/P6-02-web-sources.md) |
| P6-04 | Search (SQLite FTS5) | S | P6-02 | done | [brief](phase-6/P6-04-search.md) |
| P6-07b | Meteogram, hour slider and temperature profile (Windy review items 2, 3, 6) | S | P6-07a | done | [brief](phase-6/P6-07b-meteogram.md) |
| P6-05 | Manual capture (paste a post; text kept private) | S | P6-04 | done | [brief](phase-6/P6-05-capture.md) |
| P6-03 | Fact extraction with a local model (quotes checked; precision per method) | M | P6-05 | done | [brief](phase-6/P6-03-llm-extraction.md) |
| P6-08 | Topo map with every terrain cell scored (3D, past and forecast hours, wind compass) | L | P6-07b | done | [brief](phase-6/P6-08-topo-map.md) |
| P6-09 | Basic website: all peaks, topo map pages, scores plotted against terrain | M | P6-08 | done | [brief](phase-6/P6-09-frontend.md) |
| P6-10 | MIN reports from the current endpoint (data schema 3) | S | P2-02 | done | [brief](phase-6/P6-10-min-v3.md) |
| P6-11 | Always-on service: job table, scheduler, quiet-source alarm ([design](../docs/always-on.md)) | L | P6-10 | todo | [brief](phase-6/P6-11-service.md) |
| P6-12 | Start with Windows (approved 2026-12-24 for after the test run) | S | P6-11 | todo | [brief](phase-6/P6-12-autostart.md) |
| P6-13 | Score and rebuild the website on each new weather run | M | P6-11 | todo | [brief](phase-6/P6-13-publish.md) |
| P6-14 | Full Rockies HRDPS grid from ECCC (option A) | L | P6-11 | blocked: McKinley picks the order of P6-14 to P6-16 | - |
| P6-15 | Snow and bare ground from Sentinel-2 (option B) | L | P6-11 | blocked: as P6-14 | - |
| P6-16 | More report websites and the local model on a schedule (option C) | M | P6-11 | blocked: as P6-14 | - |
| P6-06 | Time-decay hypotheses (pluggable decay, compared against labels) | M | P6-03 | blocked: needs at least 10 reviewed labels (see Needs McKinley); D76 deferred the decay rule until it can be tested | - |

## Needs McKinley (blocking or soon)

- Merge the v1 branches (P1-01 to P5-05) into `main`, or say to keep building on the stack.
- P5-05: summit points for the 6 unplaced 11,000ers (Crown Peak, West Twin, Bryce Centre, Goodsir Centre and
  North Tower, Stutfield NE2), and a look at the 15 flagged points in `data/peaks/11000ers.toml`.
- P1-02: which extra peaks (up to 2 per region). Feature built; adding a peak is a manifest entry (see `docs/needs-from-mckinley.md` item 7).
- P1-04: answered 2026-12-24: on this Windows PC, starting at log-in, once P6-11 is tested (P6-12, D90).
- P6-14 to P6-16: which comes first (benefits and drawbacks in `docs/always-on.md`).
- P3-01: own observation files are kept local (default, D62); say if they should be public.
- Labels: review MIN candidates in the app (page Review labels; 37 candidates from 21 reports are within 2 km of a scored point) and enter field observations with `wind_effect`; the scoring harness needs at least 10 reviewed labels.

- P4-03 finding: MIN labels cannot be scored yet. The harness scores a label at a route point within 300 m
  (the observation link distance); the nearest MIN candidates are 691 m from a route point and 806 m from a
  summit-grid point, and summit grids have no B0/M1 run. Choose: score summit-grid points too (needs Sx for
  peak points), allow a larger distance for MIN labels, or rely on field labels (D69).

- P6-08 finding on that gap: with every terrain cell scored, 37 MIN candidates (14 loaded or scoured) lie inside
  the scored terrain. Choose: score labels on terrain cells too. It then needs their review and a weather
  backfill for December 2025 to February 2026 (D86).

- P6-03: mark `data/processed/extract_check.csv` (36 facts: 30 from the rules, 6 from the local model; `y` or
  `n` in the `correct` column), then `uv run mountain extract precision`. Model facts stay unreviewed proposals until then.

- P5-03: tag `v1.0.0` after the v1 branches are reviewed and merged (proposed, not created or pushed).
- P5-03: the repository has no licence file; choose one (code) before calling it a portfolio release.

## Ideas (not scheduled)

Agents add ideas here instead of building them. McKinley moves them into a phase or the upgrade timeline in `docs/roadmap.md`.

McKinley's direction, 2026-12-17 (needs a short grill before any of it is designed):

- **Evidence that ages (time decay).** The database keeps every observation, MIN report,
  forecast and weather run; their weight in a conditions summary or brief fades with age
  (for example a half-life per source type), and the age is always shown. Fits P4-01/P4-02 as
  a method upgrade; the decay rule and half-lives need a decision.
- **Very clear charts.** Applies to every P4 and P5 chart: plain titles, units, data age,
  no danger-scale colours.
- **Topo map.** Built as P6-08 (D86).
- **Wind above 700 hPa.** The highest summits stand above that level, and in low pressure it sinks below the
  model ground at Snow Dome. Adding 600 hPa wind would give the blend a level above every summit (D87).
- **Reasoning page for the average onlooker.** A plain-language "how we got this" page per
  peak and time: each step, the evidence behind it, data age, uncertainty, and links to the
  data sources, the code (GitHub) and the decision log. Extends P4-02 (brief, each sentence
  points to evidence) and the P5-01 Research page.
- **"AI thoughts".** v1 has no LLM calls (SPEC section 2). In v1 the reasoning shown is the
  rule and template trail; an LLM-written explanation is an upgrade (roadmap), and must stay
  labelled as model text, never as a verified observation.
- **Wind particles on the map** (Windy review item 5, after P6-07b). Needs a decision on the
  library (leaflet-velocity-ts or maplibre-gl-wind; Streamlit has neither built in, so it means a
  custom component) and on serving the HRDPS u/v grid to the browser. Visual context only.
- **Platform.** Web first (works on iPhone in Safari); a Windows app wrapper or iPhone app
  later. Decide at P5 (grill first).
