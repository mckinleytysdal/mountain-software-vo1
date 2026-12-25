# Architecture

How the code is laid out and how data moves through it. Update this file when a task adds
a package, a table or a CLI command.

## Data flow

```
 SOURCES                    INGEST (CLI)                  STORE (SQLite)              INTERPRET                 SHOW
 GPX tracks ............... mountain routes load ........ routes, route_points ...
 Summit points (manifest) . mountain routes load ........ peak_points (+ peak_point_cells, peak_terrain_features)
 Open-Meteo HRDPS ......... mountain weather cells/ ..... weather_cells,              exposure/ (B0, M1) ...... app/Home.py + app/pages/
                            backfill/collect              forecast_snapshots          conditions/ (P4) ........ (Overview, Peak, Input,
 NRCan MRDEM-30 ........... mountain terrain compute .... terrain_features,           evaluation/ (P4) ......... Research, Data health)
                                                          route_point_sx
 AvCan stations ........... mountain stations collect ... stations, station_obs
 AvCan forecasts .......... mountain avcan forecasts .... avcan_forecasts, avcan_areas, peak_forecast_areas
 MIN reports .............. mountain avcan min .......... min_submissions
 Field obs (TOML/form) .... mountain obs load ........... observations, evidence
 MIN label review ......... mountain labels propose ..... label_candidates -> observations (app: Review labels)
```

Raw API responses go to git-ignored `data/raw/<source>/`. Logs from `scripts/daily.ps1` go to git-ignored `data/logs/`. The database is
`data/processed/mountain.sqlite` (git-ignored). Nothing in `data/raw` or `data/processed`
is committed.

## Packages (`src/mountain_software/`)

| Package / module | Job | Status |
|---|---|---|
| `cli/` | the `mountain` command: `__init__.py` (parser, `main`, log setup, queued jobs), one module per group of commands: `ground.py` (routes, terrain), `weather.py`, `reports.py`, `scoring.py`, `pages.py`, `service.py`; `python -m mountain_software.cli` works too | built (split in D93) |
| `daily.py` | `mountain daily`: every collector once, in order, each guarded, one `source_runs` row per step; `scripts/daily.ps1` wraps it for Task Scheduler (not scheduled) | built (P1-04) |
| `schema.py`, `db.py` | `schema.MIGRATIONS`: every table as numbered steps (23 so far); `db.connect` opens the file and applies missing steps, one transaction each, also when several programs open it at once | built (split in D93) |
| `times.py`, `net.py` | the one place that turns times into stored UTC text and back (a time without a zone is refused); which network errors are worth another try | built (D93) |
| `gpx.py`, `geo.py`, `sampling.py`, `routes.py` | GPX parse, thin, 250 m route points, manifest load | built (Module 1) |
| `route_upload.py` | add a route from an uploaded GPX: check, fingerprint, save to a git-ignored folder, append to the manifest, load (app page Add a route) | built (P3-03) |
| `weather/` | Open-Meteo client, cell discovery, collector, backfill; `multimodel.py`: ECMWF, GFS, ICON and GEM on pressure levels at every summit, interpolated to any height, freezing level per model (`mountain weather summit-models`, `mountain weather summit`, a `mountain daily` step, Peak page chart) | built (Module 2, P6-07a); `hrdps_grid.py` (the whole Rockies from ECCC's announcements, one GeoTIFF per hour, D91) |
| `terrain/` | DEM window read, slope/aspect/curvature/TPI/Sx, landform map; `surface.py`: Sx for a whole window at once (P6-08) | built (Module 3, P6-08) |
| `exposure/` | `weather.py` (which hours count, wind at a point's height), `methods.py` (B0 and M1 as pure maths, `ExposureParams`), `index.py` (runs both and stores the result; other modules import everything from here), report, daily scan; `peak_exposure` scores a summit grid like a route, `score_all` / `mountain exposure all` scores every route and summit grid (also at the end of `mountain daily`), `default_as_of` picks now or the newest hour with weather; `surface.py` scores every DEM cell of a peak's window, past or forecast hours (P6-08) | built (Module 4, P5-04, P6-08) |
| `observations/` | TOML schema, validation, store, nearest route point; `form.py` writes a checked TOML file from the app's "Add an observation" page (P3-01); `report_links.py` records other people's trip reports as link + hand-extracted facts (P3-04) | built |
| `validation/` | ridge-top stations: model check (`compare`) and routine collection (`collect`, `freshness`; `mountain stations collect`, shown in `mountain status`) | built (P2-03 made it a daily source) |
| `viewer/` | data queries for the app and the static viewer page; `route_map.py`: points coloured by M1 rank quintile, palette check, pydeck map (P5-02); `topo_map.py` + `topo_map.html`: 3D topo map page, embedded in the app and written by `mountain topo export` (P6-08); `site.py` + `site_index.html`: website with every peak, `mountain site build` (P6-09) | built |
| `app/` (not a package) | Streamlit app: `Home.py`, `common.py` (database choice kept across pages, page setup, footer), `pages/1_Overview` .. `8_Topo_map`; pages read only through `src/` functions; `streamlit_app.py` is a shim to `Home.py` | built (P5-01) |
| `catalogue/` | summit-point peaks: summit grid (`peaks.py`), manifest peak checks; loaded by `mountain routes load`; `elevenk.py`: the 11,000ers catalogue (`data/peaks/11000ers.toml`, built by `scripts/build_11000ers.py` from McKinley's list, CGNDB points snapped to the DEM high point, nearest-anchor regions), read through the manifest's `peak_lists` | built (P1-02, P5-05) |
| `health/` | coverage and freshness (`coverage.py`: `mountain status`), source registry and run log (`sources.py`), range checks (`quality.py`) | built (P1-01, P1-03) |
| `avcan/` | Avalanche Canada: `client.py` (raw bytes saved, injectable fetch), `areas.py` (pure point-in-polygon, peak mapping by summit-grid majority), `forecasts.py` (`mountain avcan forecasts`), `min.py` (`mountain avcan min`: 31-day windows, pages, region boxes + 10 km, wind fields only) | built (P2-01, P2-02) |
| `labels/` | `rules.py` (text and ticked-field rules, negation per clause), `match.py` (nearest route or summit-grid point within 2 km), `candidates.py` (propose, review, stats), `promote.py` (accepted labels to observations); `mountain labels propose/stats/promote`, app page Review labels | built (P3-02) |
| `conditions/` | `summary.py`: per-peak summary as known at a time (`mountain conditions summary`), no look-ahead; `brief.py`: template brief, every sentence with evidence (`mountain conditions brief`); `compare.py`: every peak side by side (`mountain conditions compare`) | built (P4-01, P4-02, P4-04) |
| `web/` | public mountain reports (D78): `registry.py` (`data/sources/web_sources.toml`, which sites may be crawled and why), `polite.py` (robots.txt, Crawl-delay, at least 5 s per host, named User-Agent), `crawl.py` (logged fetch and the read loop every adapter shares), `page.py` (checked dates, coordinates and text), `store.py` (report and fact writer), `mcr.py` (Mountain Conditions Report adapter), `explor8ion.py` (Explor8ion trip reports, reference use only, P6-02), `facts.py` (P3-02 rules, 200-character quotes, peak by name or nearest summit), `cadence.py` (daily, every 6 h when a storm is forecast); `mountain web sources/crawl/facts` | built (P6-01, P6-02) |
| `service/` | the always-on service (D91): `jobs.py` (what runs, how often, the least each source should bring), `run.py` (the loop, one process per job, lock, backup), `publish.py` (score, build, swap the website), `autostart.py` (Task Scheduler) |
| `satellite/` | Sentinel-2 snow and bare-ground maps around each peak (D91): `sentinel.py` (search, read, classify, change by aspect), `page.py` (`snow.html`) |
| `extract/` | `llm.py`: a local model in LM Studio (localhost only) proposes wind facts from texts allowed to go to a model; quotes checked against the text (D84). `evaluate.py`: hand-check sample, precision with a Wilson interval, rules versus model; `mountain extract ...` | built (P6-03) |
| `capture.py` | posts pasted by hand (D83): text to git-ignored `data/raw/captures/`, rule facts and quotes in the database; `mountain capture add/import/list/reextract`; `extension/capture-button` is the browser button that feeds `import` (D94), Input page tab | built (P6-05) |
| `search.py` | full-text search (D81): FTS5 index over peaks, web reports, MIN reports, observations and captures (titles, places, quotes), rebuilt on change; `mountain search`, app page Search | built (P6-04) |
| `evaluation/` | `dataset.py` (labels joined to B0/M1 computed as of the observation), `splits.py` (chronological with embargo, leave one region out), `score.py` (AUC, balanced accuracy, paired bootstrap), `report.py` (`mountain evaluate` writes `docs/research-log/<date>-b0-vs-m1.md`) | built (P4-03) |

## Tables

Existing (migrations 1 to 23): `regions`, `peaks` (with summit point since 9), `peak_points`, `peak_point_cells`,
`peak_terrain_features`, `data_sources`, `source_runs`, `avcan_areas`, `avcan_forecasts`, `peak_forecast_areas`, `min_submissions`, `label_candidates`, `routes`, `route_sources`, `route_points`,
`weather_cells`, `route_point_cells`, `weather_fetches`, `forecast_snapshots` (with `quality_flag` since 10),
`dem_sources`, `terrain_features`, `route_point_sx`, `exposure_scores`, `peak_point_sx`, `peak_exposure_scores`, `observations`,
`observation_evidence`, `stations`, `station_obs`, `station_cells`, `web_fetches`, `web_reports` (with `observed_date` since 17), `web_facts`, `mm_fetches`, `mm_levels`, `mm_surface`, `search_index` (FTS5, rebuildable), `search_meta`, `captures`, `capture_facts`, `llm_reads`, `llm_facts`, `hrdps_grids`, `satellite_scenes`, `service_jobs`.

Migration 23 adds triggers that refuse a `web_reports` or `min_submissions` row with an impossible place or date,
and an index that finds the newest model run.

## Conventions

- Times: ISO 8601 UTC strings ending in `Z` in the database.
- Method versions: every derived row carries `method_version` (for example `m1-sx-transport-v7`).
- Rerun without duplicates: unique indexes plus `INSERT ... ON CONFLICT DO UPDATE`.
- Bad records: a parser raises on one bad record; the collector writes an error line and goes on with the rest.
- Log: modules use `logging.getLogger(__name__)`; results go to standard output, warnings to standard error.
- Network: each source module takes a `fetch_json` function argument so tests pass a fake.
  See `tests/fake_openmeteo.py` and `validation/stations.py` for the pattern.
- CLI: one sub-command group per source or stage (`mountain <group> <action>`). `mountain status` (`--json`) prints coverage and freshness per route.
- App: pages read through `viewer/data.py`-style query functions, never raw SQL in the page.

## Tests

`uv run pytest -q`: about 770 tests, no network. Real-data tests (`-m realdata`) skip when
the git-ignored GPX files are missing. CI (`.github/workflows/ci.yml`) runs
these tests and `ruff check` on every PR.
`tests/test_wording.py` and `tests/test_repo_hygiene.py` guard the wording and data rules.
