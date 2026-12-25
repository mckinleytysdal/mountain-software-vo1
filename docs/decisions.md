# Decisions log

Decisions Claude made while building, with the reason for each, so McKinley can
check them. Newest first within each module. Anything marked **Needs McKinley**
is also listed in [needs-from-mckinley.md](needs-from-mckinley.md).

## Working agreement (2026-11-18)

- McKinley asked Claude to keep building, testing and researching without
  stopping, and to teach and quiz **only when McKinley asks**. This overrides
  the stop-after-every-module rule in `CLAUDE.md` for this session. The
  learning log (`docs/learning-log/`) starts when the first teaching session
  happens.
- The project lives in `mckinleytysdal/mountain-software-vo1`, not in the
  11,000ers site repo. The site repo is only read (see Module 1, D7).

## Module 1: route points

**D1. Standard-library GPX parser, no GPX package.** `xml.etree` reads GPX 1.0
and 1.1 in about 80 lines. Every line can be read and taught; one less
dependency to trust.

**D2. "Cleaning" means two things only:** drop impossible coordinates (outside
±90/±180, or exactly 0,0) and drop back-to-back repeats of the same position.
It does not smooth or remove spikes. SPEC.md quotes "cleaned point" counts
(1,403 Silverhorn, 3,953 FHR); the real-data test checks whether this
definition reproduces them. If it does not, the definition used for the hand
check needs to be found, not guessed.

**D3. Thinning rule:** keep the first point, then the next point at least
10 s after the last kept one, and always the last point. Applied only when
the track is timed and its median gap is under 10 s. Untimed tracks are left
as they are.

**D4. Elevation gain uses a 3 m hysteresis threshold** on GPX elevation, after
thinning. The climb is counted only once you are 3 m above the last
reference; a 3 m drop resets the reference. This matches the "3 m noise
threshold" in SPEC.md.

**D5. Route points are placed every 250 m of along-track distance,** by
straight-line interpolation between track points, starting at the first
point and always ending at the last point (so the final gap is shorter).
Distances use the haversine formula on a 6,371,008.8 m sphere.

**D6. One `route_sources` row per route** (primary key = `route_id`), holding
source, URL, file name, SHA-256 of the file, download date, terms note, the
GPX `creator`, copyright author and licence tags, and two flags:
`redistribution_allowed` and `committed_to_repo`. The committed
`data/routes/manifest.toml` holds the same facts, so the manifest is the
human-readable source and the table is its copy.

**D7. North Victoria verification used the 11,000ers site geometry.** The
Strava GPX is on McKinley's computer, not in this cloud session. The site repo
already publishes a simplified copy of the same recording
(`src/data/tracks/victoria-north.json`, 867 points, no times). Claude decoded
it into the git-ignored `data/routes/local/` folder to test the pipeline and
find real weather cells. Result: 24.20 km, +1,896 m GPX gain, max 3,384 m,
98 route points. It cannot check the 33.0 km raw / 24.97 km thinned numbers,
because the site copy has no timestamps.

**D8. North Victoria's summit is the north peak, 3,388 m.** SPEC.md said
"about 3,464 m, so the track reads about 70 m low". 3,464 m is the south
(main) summit of Mount Victoria. The site lists the north peak at 3,388 m,
and the track tops out at 3,384 to 3,392 m, so the track is within a few
metres. The manifest now uses 3,388 m. **Needs McKinley** to confirm.

**D9. Own tracks are git-ignored until cleared.** `data/routes/own/*.gpx` is
ignored. To commit the North Victoria file after the privacy check, add a
`!data/routes/own/<file>` line to `.gitignore` and set
`committed_to_repo = true` in the manifest. A test fails if any GPX is
tracked that the manifest does not mark as committed.

**D10. Expected file names.** The manifest names where each GPX file should
go (for example `data/routes/third_party/silverhorn_caltopo.gpx`). McKinley
renames the files to match, or edits the `file` field.

**D11. Real-data tests use stated tolerances:** distance 1 %, GPX gain 5 %,
maximum GPX elevation 5 m, clean point count exact. They skip when a file is
missing, so a clean checkout passes.

## Module 2: weather collector and backfill

**D12. Three Open-Meteo services, each for one job** (details in
[weather-data.md](weather-data.md)):
- Forecast API: only to find which grid cell each route point is in.
- Single Runs API (`run=` parameter): true forecasts with a known issue time.
  Archive from 2026-04-02. Used for the daily collector and for backfill.
- Historical Forecast API: stitched series back to 2023-03-03 with no issue
  time. Stored as `product = 'historical_stitched'` with `issue_time_utc`
  NULL, and never called a forecast.

The Previous Runs API (fixed 24 h, 48 h, ... offsets) is not used yet. Single
runs give the exact issue time, which is stronger. Previous Runs can be added
for lead-time error work later.

**D13. Raw model values, not Open-Meteo's mountain correction.** By default
Open-Meteo picks a nearby "land" cell with similar elevation and adjusts
temperature to a 90 m DEM height at the requested point. Claude requests
`cell_selection=nearest` and `elevation=nan`, which returns the nearest grid
cell's own values and its model elevation. Reason: the spec wants each cell
fetched once and shared by all its route points; downscaled values would
differ per point. The elevation difference between route point and cell is
stored (`ele_offset_gpx_m`) so a correction can be applied later, openly.

**D14. A cell is named by the grid coordinates the API returns,** rounded to
6 decimals, per model. Cell discovery sends route point coordinates in
batches of 50 and reads back the grid coordinates. Before storing a forecast,
the collector checks the API used the same grid coordinates again ("cell
drift" check).

**D15. Units are requested explicitly** (`celsius`, `kmh`, `mm`, timezone
GMT) and checked on every response. A mismatch stops the write. Columns carry
the unit in their name (`wind_speed_10m_kmh`), and each fetch stores the unit
strings it received.

**D16. Database guarantees, not just code:** a CHECK constraint makes a
single-run row carry an issue time and lead hours, and a stitched row carry
neither. A unique index on (cell, model, product, issue time or 'unknown',
valid time) makes duplicates impossible; writes are upserts.

**D17. Backfill run hours default to 00 and 12 UTC** (2 runs a day). HRDPS runs
4 times a day; fetching all 4 for 90 days doubles the calls for little gain at
this stage. `--run-hours 0,6,12,18` gets all four. For a single trip date,
runs start the day before (the forecast a party would have carried).

**D18. "Last N days" = the N whole UTC days ending yesterday.**

**D19. The free tier is shared and flaky from this cloud session.** The API
sometimes answers "Daily API request limit exceeded" after a few calls, most
likely because the cloud egress IP is shared. The collector retries with
back-off, stops a backfill cleanly when still limited, and skips runs already
stored, so a rerun continues where it stopped. On the Mini PC this should be
rare.

**D20. The daily schedule is not switched on.** `uv run mountain weather
collect` is the command a scheduler would run. No cron job, systemd timer or
cloud schedule exists.

## Module 3: DEM terrain features

**D21. DEM = NRCan MRDEM-30 DTM** (30 m, bare earth, Canada-wide, one
cloud-optimised GeoTIFF, Open Government Licence - Canada 2.0, EPSG:3979).
A route's window is read over HTTP in about a second and cached in
git-ignored `data/raw/dem/`. NRCan HRDEM (1-2 m lidar) was checked: the STAC
catalogue lists a mosaic tile and a BC East Kootenay lidar project near Lake
Louise, but the Alberta side is unlikely to be covered. HRDEM is a later
upgrade where coverage exists. Copernicus GLO-30 is reachable as a fallback.

**D22. Aspect is converted from grid north to true north.** In EPSG:3979 grid
north is about 19° off true north at North Victoria (central meridian
-95°). Without the correction every aspect, and every leeward test, would be
19° wrong. The convergence is stored per route point. Wind directions are
converted the other way before Sx is computed.

**D23. Features per route point:** DEM elevation (bilinear), slope and aspect
(Horn 1981), curvature (minus the Laplacian; positive = convex), TPI at
150 m and 1,000 m (raw and standardised over the window), Weiss slope
position from the 1,000 m TPI, a rule-based landform class, and Sx.

**D24. Landform classes (method terrain-v2), first rule wins:** ridge
(small TPI > +1 SD, or > +0.5 SD on high ground), couloir/gully (small TPI
< -1 SD and slope >= 30°), basin/valley (large TPI < -0.5 SD and slope <
25°), steep face (slope >= 30°), open slope. Version 1 let the large TPI alone
mark ridges; on the North Victoria map that painted whole upper mountains as
"ridge", so it was replaced (failed approach, kept here on purpose).

**D25. Glacier, rock and snow are surface classes, kept separate** from
landform and stored as `unknown` until glacier outlines (RGI) and imagery
(Sentinel-2) are added.

**D26. Sx (Winstral et al. 2002) for 36 wind directions** (every 10°, true
north), each averaged over a 30° window in 5° steps, at search distances
100 m and 300 m. Positive = sheltered by higher ground upwind, negative =
exposed. Parameters are stored with every row and are pending a literature
check (see the research log).

**D27. Map colours are categorical** (purple, blues, teal, brown, grey) and
avoid the green-yellow-orange-red-black danger scale. The map has a true-north
arrow because the grid is drawn grid-north-up.

## Module 4: first exposure index

**D28. Output = "relative exposure to potential wind loading"**, a rank from
0 to 1 among the points of one route for one time window. When every point
scores the same (for example no transport at all), the index is left empty
and the report says "no result for this window", rather than showing 0.5
everywhere.

**D29. B0 baseline:** leeward when aspect (true north) is within ±45° of the
downwind direction. Reported per point as the fraction of hours leeward.

**D30. M1 (method m1-sx-transport-v2):** for each hour,
transport = ((U - Ut) / Ut)^3 above the threshold Ut (25 km/h), times a snow
supply term (0.2 for old snow, rising to 1 with 20 cm of snowfall in the
previous 72 h), times sin(Sx) for that hour's wind direction (100 m search).
Positive Sx adds to loading, negative to scour. Net = loading - scour,
summed over 72 h. Every constant is a parameter stored with the result and
is a first guess pending the literature check.

**D31. Ridge-top wind drives M1, not 10 m wind.** In 90 days of HRDPS data
(2026-08-20 to 2026-11-17), the 10 m wind at the North Victoria summit cell
never exceeded 25 km/h (maximum 18 km/h), while 700 hPa wind on a sample day
reached 61 km/h. The 10 m wind sits over a model surface about 1,000 m below
the summit. M1 v1 used 10 m wind and found no transport at all on any day
(failed approach, kept on purpose). The collector now also stores 700 hPa wind
speed, direction, geopotential height and temperature (10 variables, still
one API call per location), and M1 uses 700 hPa wind by default
(`--wind-level 10m` remains available for comparison).

**D32. No look-ahead in the index:** each hour uses the newest model run that
was already published at the as-of time (run time + 3 h publication lag,
from Open-Meteo's 1-3 h figure for regional models). The data age reported is
as-of minus that run time.

**D33. Adding a collector variable makes older runs count as incomplete,** so
a rerun of the backfill fetches them again and fills the new columns by
upsert (no duplicate rows).

## Literature check (2026-11-18)

**D34. Parameters revised after the literature check** (details and citations
in [literature.md](literature.md)): M1 transport now grows with U^4, not U^3
(m1-sx-transport-v3); M1 uses Sx at 300 m by default, 100 m kept as a
sensitivity run; the 25 km/h threshold is tied to Avalanche Canada's
ridge-top wind classes. The MRDEM attribution now credits Copernicus GLO-30,
as its licence requires. The ±45° leeward window and the TPI radii have no
published standard; they stay as stated choices.

## Module 5: field template and observations

**D35. Observations are TOML files** (`templates/field_observation.toml` is the
template), checked by `mountain obs load`. TOML because it is plain text,
readable on a phone, diff-friendly in git, and Python reads it without a
package. Each entry is labelled fields plus one plain sentence, as SPEC.md asks.

**D36. Times must carry a time zone** and are stored in UTC. A bare date is
allowed with `time_precision = "day"`. Observed time and published time are
separate fields, and a published time before the observed time is refused.

**D37. The main label is `wind_effect`** (loaded, scoured, mixed, none_seen,
unknown). The landform and aspect fields are on the observation itself, so a
label can be checked against both the DEM class and the observer's own view.

**D38. Someone else's report must carry a link** (and never a copy of their
text or photos). A quote is allowed only as evidence for one's own writing.

**D39. Observations link to the nearest route point within 300 m** when they
have coordinates, so they can be compared with that point's exposure index.

**D40. Summit backfill from McKinley's published trip reports.** The 8
completed summits are covered by 6 reports on the 11,000ers site. Photo EXIF
GPS and times are stripped from the site copies, so the "photo times and GPS"
route in SPEC.md is not possible from there. Instead, condition statements
were drafted from the report text with the exact quote as evidence,
`confidence = "low"` and `needs_review = true`. They have no coordinates
until McKinley adds them from his original photos or tracks.

## Fixes after an independent code review (2026-11-18)

**D41.** A review of the branch found two real bugs and several risks. Fixed:
- Look-ahead: stitched archive values were used right up to the as-of time,
  although the run behind them was not yet published. They now count only
  when valid time + 3 h <= as-of. Regression test added.
- The 72 h fresh-snow memory only saw snow inside the scoring window; it now
  reads the 72 h before the window too (M1 v4). The window now has exactly
  72 hourly values (start excluded).
- Exposure scoring now uses only the newest DEM's terrain rows and the
  configured weather model.
- `routes load` skips a route whose file and method are unchanged, because a
  reload cascades through the foreign keys and deletes weather links, terrain
  and stored exposure results. `--force` reloads.
- The cached DEM window is refetched when the route reaches outside it.
- Route dates and date-only observations use Rockies local time
  (America/Edmonton), not UTC dates (schema migration 7 renames
  `track_date_utc` to `track_date_local`).
- An observation's `forecast_issue` after its observed time is rejected.
- The threshold applied to 700 hPa wind is intended: Avalanche Canada's wind
  classes describe ridge-top wind. The station check (next) tests this.

## Station check and wind blending (2026-11-18)

**D42. Model wind is checked against Avalanche Canada ridge-top stations**
(Bosworth Upper, Tangle Ridge, Burstall Pass), using their open API. Raw
station data is never committed (their terms forbid reproduction without
consent); only summary statistics are published (`docs/stations.md`).

**D43. M1 v5 mixes 10 m and 700 hPa wind by height.** Each route point gets a
wind mixed on east/north components with weight (point DEM height - model
cell height) / (700 hPa height - model cell height), clamped to 0-1. On 90 days
at Bosworth Upper this had the lowest error (MAE 7.2 km/h vs 8.2 for 700 hPa
alone and 17.6 for 10 m). With pure 700 hPa wind, valley-floor gullies near
Lake Louise ranked highest on 2026-11-09 because they received ridge-top
wind; with the mix, the top points are the upper NE ridge. Options `700hPa`,
`hybrid` and `10m` stay available.

**D44. Migrations run one transaction each.** A numbering mistake put the
route-date rename before the observations step; a database at version 6
skipped it. Fixed order, made each step atomic, and added tests for both.

## GPX files received (2026-11-18)

**D45. Real tracks checked.** North Victoria (own Strava): 32.99 km raw,
24.96 km after 10 s thinning, +1,843 m, max 3,392 m, so it matches the hand
check. Sir Douglas (13.99 km, 814 points) and FHR (20.91 km, 3,953 clean
points) match. Silverhorn matches on distance (10.52 km), gain (+1,598 m)
and max elevation (3,457 m), but the file has 1,611 points with no repeats,
and no simple rule gives SPEC.md's 1,403 "cleaned points". That one count is
not checked.

**D46. North Victoria track committed untrimmed**, by McKinley's decision
("commit it"). The three other tracks have unknown or third-party origin
and stay git-ignored: the repo is public, and the Sir Douglas file carries a
Trail Amigo copyright notice.

**D47. North Victoria summit height 3,388 m confirmed by McKinley.**

## Terrain source check (2026-11-20, read-only)

**D48. No route point sits on lidar-derived ground; all 287 use the
Copernicus-based part of MRDEM-30.**
- The MRDEM product specification (Edition 1.2, 2025-06-20, section 11.5)
  confirms a per-pixel source layer, MRDEM-30-SOURCE (called DTMS in its
  glossary): 1 = adjusted Copernicus GLO-30, 5 = blended edge zone,
  10 = HRDEM lidar mosaic. Where the value is 10, the 30 m terrain was
  resampled from 1 m lidar.
- Read at every route point (`mrdem-30-source.tif`): North Victoria 101/101,
  Silverhorn 44/44, Sir Douglas West Ridge 57/57, French-Haig-Robertson 85/85
  are value 1 (Copernicus). None is 5 or 10.
- HRDEM lidar checked directly (NRCan STAC and the canelevation-dem bucket,
  2026-11-20). Items whose bounding boxes touch the study areas:

| Item | Type | Resolution | Year | Lidar at route points |
|---|---|---|---|---|
| BC-BC_East_Kootenay_UTM11_2015-1m | lidar project (hrdem-lidar) | 1 m | acquired 2015 (per project name; STAC date 2017-10-06) | 0 of 243 inside its extent |
| 3_4-mosaic-1m / 3_4-mosaic-2m | HRDEM mosaic tile (Icefield, Lake Louise) | 1 m / 2 m | mosaic built 2025 | 0 of 145 |
| 3_3-mosaic-1m / 3_3-mosaic-2m | HRDEM mosaic tile (Burstall) | 1 m / 2 m | mosaic built 2025 | 0 of 142 |

- Across each study area (route plus 2 km), lidar covers 0 % at Icefield and
  Lake Louise and about 1 % at Burstall: one BC-side patch whose nearest pixel
  is about 3.5 km from the Sir Douglas route (km 9) and 5.4 km from FHR,
  farther than any terrain search used (Sx 300 m, TPI 1 km).
- Consequence: today every route point's terrain is MRDEM-30, from Copernicus
  (TanDEM-X, 2011-2015) with forest and settlement removal. No pipeline output
  was changed by this check.

## Build-ready restructure (2026-12-17)

Decided by McKinley in a short grill session.

**D49. Agents build, McKinley learns after.** Claude Code or Codex builds each task end to
end, then teaches what it built when McKinley asks or at the end of a phase. This replaces
the stop-teach-quiz-wait rule of Prototype 0. `AGENTS.md` points Codex at the same rules as
`CLAUDE.md`.

**D50. v1 scope.** A simplified but feature-rich model centred on data aggregation, user
input and interpretation across a few peaks (3 regions, 4 routes, up to about 6 peaks).
Advanced methods move to an upgrade timeline (`docs/roadmap.md`). `SPEC.md` is now the v1
spec; the Prototype 0 spec is archived at `docs/spec/prototype-0.md`.

**D51. Work is organised as task briefs.** `tasks/backlog.md` orders 18 tasks in 5 phases;
each brief in `tasks/phase-N/` has acceptance criteria and verify commands. The wording test
now also covers `tasks/` and `.claude/`.

**D52. Restructure lands as a PR stacked on PR #1**, so the Prototype 0 code review and the
docs reshuffle stay separate.

## Phase 1: Foundation (2026-12-17)

**D53. Text files are read and written as UTF-8, and the app's cached connection may cross
threads.** On McKinley's Windows PC the suite failed before any Phase 1 work (16 failures):
Python's default text encoding there is cp1252, so JSON fixtures with `°C` and the wording
test's Markdown files decoded wrongly, and raw Open-Meteo responses were written in cp1252.
Every `read_text`, `write_text` and text `open` now passes `encoding="utf-8"`. The Streamlit
app keeps one cached SQLite connection while page reruns may use another thread, which
raised `ProgrammingError`; `db.connect` gained `check_same_thread` and only the app sets it
to `False`. No behaviour changes on Linux CI.

**D54. How `mountain status` judges coverage (P1-01).** Freshness is the age of the newest
*issue* time of a single-run forecast for the route's cells, measured from the time the
command runs; runs issued after that time are ignored. A route is `stale` when that age is
over 36 h, and also when no single run is stored at all (stitched archive values have no
issue time, so they never count as fresh). Exactly 36 h is not stale. A route is `missing`
when it has no weather cells or no terrain features; both flags can show together. An
"exposure run" is one distinct (method, method version, as-of time), not one row per route
point. An observation belongs to a route when its `route_id` matches, or, when it has no
`route_id`, when its nearest route point is on that route. The labelled wind-effect values
(`loaded`, `scoured`, `mixed`, `none_seen`) are now one shared constant in `viewer/data.py`.
`coverage(conn, now_utc)` takes the time as an argument so tests never depend on the clock.

**D55. Summit-point peaks (P1-02).** A peak with `summit_lat`, `summit_lon` and
`summit_source` in the manifest gets a sample grid: the summit (ring 0) plus rings every
250 m out to `sample_radius_m` (default 1,500 m, inclusive) on 8 bearings (N, NE, ... NW),
49 points by default, on a sphere (`catalogue/peaks.py`, method `summit-grid-v1`). Why: 250 m
matches the route-point spacing, 8 bearings cover every aspect class that B0 uses, and 1.5 km
reaches the upper slopes of a Rockies summit block without running into the next valley; at
HRDPS's ~2.5 km cells the grid touches 1 to 4 cells. The grid lives in its own tables
(`peak_points`, `peak_point_cells`, `peak_terrain_features`, migration 9) because the existing
link tables have foreign keys to `route_points`; route behaviour is unchanged. Cell discovery
and terrain compute share their sampling code between both point sources. `cells_for` now
includes summit-grid cells, so `weather collect` also fetches them (a few more cells per
region). Sx is not computed for peak points (no v1 task needs it yet). A grid is rebuilt only
when its points change; rebuilding drops its cells and terrain through the foreign keys, as a
route reload does. The brief said "the 4 existing peaks"; the manifest has 3 (Athabasca,
Victoria North, Sir Douglas). French-Haig-Robertson is a traverse with no `peak_id`, so no
fourth summit was invented. Summit sources: Victoria North = highest point of McKinley's own
track (51.38506, -116.31259); Athabasca = NRCan geographical name point (52.180556,
-117.201667); Sir Douglas = Wikipedia (50.7225, -115.338889). The last two are name points,
good to about 100 m, and were not checked against the DEM. A route that names a `peak_id`
not in `[[peaks]]` is now a manifest error.

**D56. Source registry, run log and range flags (P1-03).** Migration 10 adds `data_sources`
(seeded with Open-Meteo HRDPS, NRCan MRDEM-30, Avalanche Canada stations, forecasts and MIN,
and own observations; licence and terms text are required by a CHECK) and `source_runs`.
The seed lives in the migration, so licence text changes need a new migration, which keeps
the history of what terms applied when. `weather collect` and `weather backfill` each write
exactly one `source_runs` row per call through `health.sources.logged_run`: `ok` when the
report has no errors, `partial` when it has errors but wrote rows (for example a rate limit
halfway through a backfill), `failed` when it has errors and wrote nothing, or when an
exception escapes (the row is written, then the exception is raised again). A run that
finds the newest model run already stored is `ok` with 0 rows. Stations get their run rows
in P2-03, when they become a regular source. `forecast_snapshots.quality_flag` (method
`range-check-v1`) names every column outside these inclusive limits: wind speed, gusts and
700 hPa wind 0 to 250 km/h, 2 m and 700 hPa temperature -60 to +40 C, snowfall >= 0,
wind directions 0 to 360. Flagged rows are stored and counted, never dropped; a later
upsert with good values clears the flag. Precipitation and geopotential height are not
checked (the brief did not ask for them). `mountain status` shows a flagged-row count per
route or summit grid and a "sources (last run)" section; `--json` stays a list of route and
grid objects (each with `flagged_rows`) so its P1-01 shape does not change.

**D57. One guarded daily round, nothing scheduled (P1-04).** `mountain daily` runs a fixed
list of steps in order: weather now, then Avalanche Canada forecasts, MIN and stations, which
are listed as "not built yet" until P2-01 to P2-03 fill them in. `mountain daily` writes the
`source_runs` row for each step itself (the collector's own logging is switched off there with
`log_run=False`), so every step gives exactly one row even when it raises; an exception is
caught, logged as `failed`, and the next step runs. The exit code is 0 only when every step
that ran was `ok` (`partial` or `failed` give 1), so a scheduler can see a bad round. The
weather step runs cell discovery before collecting, so peaks or routes added since the last
round get cells without a manual step; discovery makes no calls when nothing is new.
`scripts/daily.ps1` finds `uv` on PATH or in `~\.uv\bin`, appends all output to
`data/logs/daily.log` (git-ignored, hygiene test) and keeps `$ErrorActionPreference =
'Continue'`, because 'Stop' would end the script on any stderr line in Windows PowerShell 5.1
before the exit code is logged. The Windows Task Scheduler and systemd recipes are in
`docs/minipc-setup.md`; a test checks that no code in `src/` or `scripts/` calls a scheduler.

**D58. Fixes found while running Phase 1 on real data (2026-12-17).** (1) A collector run that
stored rows and then crashed was logged as `failed, 0 rows` (seen live: a backfill stored
1,728 rows, then Open-Meteo's single-runs API timed out). `RunLog.track(report)` now follows
the collector's report while it fills, so the row records the rows already written and says
`partial`; `mountain daily` steps get their `RunLog` and track their reports the same way, and
a step that crashes after storing rows is `partial`, not `failed`. (2) The Explore page said
"No weather in this window" when the window had only stitched archive weather; it now says the
data age is unknown and why (`viewer.data.window_caption`). (3) The Run pipeline page used a word the wording rules ban,
and the overview PDF script quoted the banned words while stating the rule; both are reworded
and `tests/test_wording.py` now also covers `app/` and `scripts/`. (4) The app checklist showed
"Exposure index on one peak" as done whatever the database held; it is now done only when a
route has stored B0 and M1 results, and the route-points item no longer claims real-data checks
passed.

## Phase 2: Aggregation (2026-12-18)

**D59. Avalanche Canada forecasts are stored as links and times only (P2-01).** `mountain
avcan forecasts` fetches `/forecasts/en/areas`, `/metadata` and `/products`, saves each body
byte for byte to `data/raw/avcan/` (git-ignored), and stores per forecast only the area,
`dateIssued` and `validUntil` as separate UTC fields, time zone, title, link and owner
(migration 11: `avcan_areas`, `avcan_forecasts` unique on area + issue time,
`peak_forecast_areas`). Forecast text, highlights, problems and danger ratings stay in the
raw file: Avalanche Canada's terms do not allow republishing them, and our output is shown
beside the official forecast, never merged into it. Area titles come from the metadata
endpoint (the areas GeoJSON has only a hash id). A peak gets the forecast area that holds the
most points of its 49-point summit grid (method `summit-grid-majority-v1`), with ties going
to the summit's own area. Why not the summit point alone: Mount Sir Douglas's summit point
lies about 300 m west of the Kananaskis area, on the BC side of the Continental Divide, where
no forecast is issued; 14 of its 49 grid points fall inside Kananaskis and none in any other
area, so it maps to "Bow Valley-Highwood Pass-North 40-Spray - KLakes", the area
docs/avalanche-canada-api.md recorded from the route centre. The stored row keeps
`points_inside`, `points_total` and `summit_inside` so that weak matches stay visible.
Athabasca and Victoria North are 49/49. The brief says "4 peaks"; the manifest has 3
(French-Haig-Robertson is a route without a peak, and lies in the Sir Douglas area).
Point-in-polygon is a pure-Python ray-casting test with holes, no new dependency.
Fixtures: `scripts/capture_avcan_fixtures.py` was run in a Claude session on McKinley's
Windows PC on 2026-12-18 (cloud sessions are blocked, this one was local); it keeps the 3
study-area polygons (about 100 KB, not simplified so boundary tests stay real) and their 3
products stripped to ids, link, owner, times and title. `mountain daily` now runs this as its
second step.

**D60. MIN reports: region boxes, wind fields only, no text (P2-02).** `mountain avcan min
--since ... [--until ...]` reads `/min/en/submissions` in 31-day windows (the API refuses
longer ranges) and follows its pages (`pagesize=200`). A report is kept when its location is
inside a region's bounding box (route points and summit-grid points) grown by 10 km; the box
is a simple first cut, so a report in a neighbouring valley inside that box is kept. For kept
reports the detail endpoint gives `submissionDatetime`, stored as `published_utc` next to
`observed_utc` (the list's `datetime`). Stored per report: id, the two times, location,
region, title, public link, author handle, observation types, a whitelist of wind-related
fields as JSON, photo count, raw path (migration 12). Free text and photo links stay in the
raw detail file in `data/raw/min/`; P3-02 reads them there for evidence quotes. Details are
fetched only for reports not yet stored, so a rerun costs one request per page and adds no
rows (`--refresh` fetches them again). `mountain daily` reads the last 7 days of
observations, because reports are often posted days late. Fixtures were captured in a local
session on 2026-12-18 from December 2025: 6 reports near the peaks and 2 far away, with
synthetic ids (`fixture-NNNN`), handles and titles, coordinates rounded to 0.001 degrees, and
only the whitelisted wind fields; a hygiene test checks for photo links, account ids and
comments. Live run the same day: 2,148 reports from December 2025 to February 2026, 161 inside
our regions (Burstall 52, Icefield 29, Lake Louise 80), 89 of them with a wind field. The
2026-27 season so far returned only 1 report Canada-wide since 1 November.

**D61. Ridge-top stations are a daily source (P2-03).** `mountain stations collect` (and the
fourth `mountain daily` step) fetches the station list, then the last 7 days of hourly
measurements for the three chosen stations (Bosworth Upper, Tangle Ridge, Burstall Pass),
upserting on (station, hour), so a rerun adds no rows. Seven days, not one, so a missed
day or a late station upload is filled in on the next run. One station failing is recorded
and the others still run (the run is then `partial`); a station missing from the list is an
error, not a silent skip. `rows_written` here counts upserted hours (435 on each live run on
2026-12-18), not new hours; the MIN collector counts new rows, because it skips stored
reports before fetching. `mountain status` gains a stations section with the newest
measurement, age and 7-day row count per station, marked STALE past the same 36 h limit as
the weather; `mountain status --json` is unchanged (route rows only). No schema change:
migration 8 already had `stations` and `station_obs`.

## Phase 3: Input (2026-12-18)

**D62. Observation form: validate first, write once, keep local (P3-01).** The app's "Add an
observation" page fills a dict, and `observations/form.py` checks it with the same
`parse_observation` the loader uses, writes one `[[observations]]` TOML file, reads the text
back and checks it again, then the app loads it with `store_observations`. A failed check
writes nothing and shows the schema's message ("landform: 'cliff' is not one of ridge, ...").
Files are named `<local date>-<peak>-<n>.toml`; opening with mode `x` means an existing file is
never overwritten. Python reads TOML but has no writer, so `to_toml` writes the small subset
the schema uses (a JSON string is a valid TOML basic string); no new dependency. Own files go
to git-ignored `data/observations/own/`: that is the brief's default while McKinley has not
said they may be public, and it is undone by removing one `.gitignore` line. Times are entered
as a local date and clock time with a named zone (default America/Edmonton), so the offset
comes from tzdata, not from the user. While testing, the December 2026 offset came out as
-06:00, not -07:00: Alberta moved to permanent UTC-6 ("Alberta Time") on 1 November 2026
(alberta.ca), and tzdata 2026f has it. The template's "MST is -07:00" note now says so. Older
records keep their own offsets, so nothing stored changes.

**D63. MIN labels: visible rules propose, a person decides (P3-02).** `mountain labels
propose` runs six text rules and three ticked-field rules over every stored MIN report and
writes one candidate per (report, rule) to `label_candidates` (migration 13): proposed
`wind_effect`, a quote of at most 200 characters (kept in the git-ignored database only), and
the nearest route or summit-grid point within 2 km, else "region". Rules: wind slab, wind
loading or cross-loading, cornices/pillows/drifts → loaded; scoured, stripped, sastrugi,
wind-hammered → scoured; wind-affected snow, wind crust, ticked `windAffected` → mixed (wind
changed the surface, direction unknown); "no wind effect" and similar, ticked
`noWindExposure` → none_seen; a lee or cross-loaded avalanche start zone → loaded. A word with
a negator in the four words before it, in the same clause, does not fire ("no wind slab");
"no wind" alone is weather and proposes nothing. The keyword list came from counting phrases
in the 161 stored reports (for example "wind slab" in 34, "wind affect/effect" in 34). A rerun
refreshes candidates still waiting and never touches reviewed ones. Review happens only in
the app (one candidate at a time, nearest first; accept, reject, or accept with another
label); nothing is accepted automatically. All accepted candidates of one report become one
observation `min-<submission id>` (source `min_report`, confidence medium, the link as
evidence, never the text): one label stays; loaded + scoured or mixed gives mixed; none_seen
with a wind label is a conflict and is not promoted; withdrawing every acceptance removes the
observation. Time precision is "day" when the MIN time is local midnight (the date-only case),
else "hour". First live run (2026-12-18): 165 candidates from 93 of 161 reports; 37
candidates from 21 reports within 2 km of a scored point, 128 region-level. Known limits:
keywords cannot tell a buried old wind slab from new loading, or which aspect was loaded; the
reviewer must. Region-level candidates are context, not labels for a specific point.

**D64. Route upload: check first, fingerprint, never committed (P3-03).** The app's "Add a
route" page hands the file bytes to `route_upload.add_route`, which parses and processes the
track in memory first, then refuses a reused route_id, an unknown region or peak, and any file
whose SHA-256 matches a manifest track on disk or a `route_sources` row (the same file
uploaded twice, under any name). The file is saved as `<route_id>_<first 8 hash chars>.gpx`
in `data/routes/third_party/` or `data/routes/own/`; both are git-ignored, and the manifest
entry always says `redistribution_allowed = false` and `committed_to_repo = false`, so an
upload can only become public by a deliberate manifest edit plus a `.gitignore` exception
(the D46 process). The block is appended as text so the manifest's comments survive, in the
file's own line endings; if the manifest then fails to parse, the manifest is restored byte
for byte and the saved file is removed. The normal loader then loads it (other routes are
skipped as unchanged). Editing and deleting routes stay out of scope. The manifest itself is
committed, so a new entry shows up in `git status` for McKinley to commit or drop.

**D65. Trip-report link register (P3-04).** Other people's reports are entered on the "Add an
observation" page, second tab, and stored through the same checked path as own observations:
one `other_report` observation per report, confidence `low` by default, trip date as
observed time (precision "day"), publication date separate, the facts the reader extracted as
ordinary observation fields, and one `link` evidence row with the URL, author and an optional
quote. The schema now refuses a quote over 200 characters on any `other_report` or
`min_report` evidence, so hand-written TOML files follow the same rule as the form, and
refuses a non-http(s) link. A peak is required so every report counts in `mountain status`
(summit-grid row, or the route row when a route is given). Files go to git-ignored
`data/observations/reports/` with keys prefixed `report-`: without the prefix, a report and
an own observation from the same day and peak would get the same key and one would overwrite
the other in the database (caught while testing). No scraping and no automatic extraction.

## Phase 4: Interpretation (2026-12-18)

**D66. Conditions summary: one cell, ridge-top wind, known-by-then only (P4-01).**
`conditions.summary.summarise(conn, peak_id, as_of)` reads the weather of one model cell: the
cell of the summit point, or for a peak with only a route, the cell of that route's highest
point (said in a caveat). All weather goes through `best_available_weather`, so an hour uses
the newest run published by `as_of` (issue time + 3 h); a run published later is ignored even
when stored (tested). Wind is the 700 hPa wind (ridge-top, about 3,000 m, D43) over the last
72 h: max, mean, hours above the 25 km/h transport threshold, and the prevailing direction
as an unweighted circular mean with an agreement value (1 = all hours the same direction,
0 = no prevailing direction; 350 and 10 give 0). Snowfall sums over 24 h, 72 h and 7 days.
Summit temperature is read off the straight line through the 2 m temperature at the model
surface and the 700 hPa temperature at its height, extended to the published summit height;
`best_available_weather` now also carries those two temperatures (no change to B0 or M1). The
exposure part uses the newest stored B0+M1 run of the peak's routes whose window ended by
`as_of`, and lists the 5 points where both indices are highest (ranked by the smaller of the
two). The official forecast is the newest one issued by `as_of` for the peak's area, with its
link. Every gap is a caveat, never an exception: no cell, no weather, missing hours, stitched
archive hours, flagged rows, a model run older than 36 h, an exposure run more than 36 h
older than `as_of`, no or expired official forecast. Hours missing only at the very end
within the 3 h lag are said once as "not yet published" (they occur with stitched archive
data; a forecast run published earlier already covers them).

**D67. Conditions brief: fixed templates, evidence per sentence (P4-02).** `render_brief`
turns a conditions summary into seven sentences in a fixed order: snow, ridge-top wind,
summit-height temperature, exposure points, data age and limits, the official forecast (or
"No official forecast found for this peak at this time" with the general link), and the
disclaimer that this is relative exposure to potential wind loading, not a hazard rating,
an official warning or a verified observation. Each template is chosen by one threshold in
`BriefThresholds` (72 h snow under 1 cm / under 10 cm / more; 12 or more of 72 h above the
transport threshold; direction named only when agreement is at least 0.5; summit maximum
above 0 °C; data older than 36 h), and the thresholds are printed with the brief. Each
sentence carries evidence items (source, time, value) shown as numbered notes. The wind
sentence describes when wind can move snow; it never says what a slope will do. No LLM text
(SPEC section 2). Snapshot files in `tests/snapshots/` pin the wording for three made-up
situations (calm, storm with wind, missing data); a test reaches every template branch and
checks every sentence for evidence and every brief for the banned words plus the bare verb
and "danger rating".

**D68. Cross-peak table: side by side, never ranked (P4-04).** `mountain conditions compare`
runs the P4-01 summary for every peak at one as-of time and prints one row per peak, sorted
by region and then peak id, whatever the values: 72 h model snowfall, hours of ridge-top wind
above the transport threshold out of the hours known, prevailing wind direction, data age,
official forecast issue time and the number of caveats. No column combines values into a
score, so the table cannot be read as a ranking of conditions. Missing values print as
"missing" and each row lists what is missing (weather, data age, official forecast). Data
age is in every row because two rows built on data of different ages are not comparable.

**D69. B0 vs M1 harness: exposure computed as of each label, honest when labels are few
(P4-03).** `mountain evaluate` takes reviewed observations labelled `loaded` (1) or
`scoured` (0) within 300 m of a route point, and computes B0 and M1 for that route as of the
observation time rounded down to the hour, with `route_exposure` (only runs published by then).
Computing per label instead of reading stored runs makes look-ahead impossible by
construction (tested: changing every run issued after the label changes nothing). `mixed` and
`none_seen` are counted, not scored; drafts are left out. Scored values: M1 relative index
within the run (0..1, so a stormy and a calm day are comparable) and B0 fraction of hours
leeward. ROC AUC needs no cut-off; balanced accuracy uses a cut-off chosen on the training side
only. Paired bootstrap, 1,000 resamples, seed 20261218, 90 % percentile intervals, plus the
share of resamples where M1 beats B0. Splits: chronological by whole local days, about 30 %
latest labels as test, with a 3-day embargo after the cut (a 72 h window reaches back across
it); and leave one region out, so Sir Douglas and FHR (both `burstall`) are always on one side.
B0 and M1 have no fitted weights, so "training" only sets the balanced-accuracy cut-off. NumPy
only, no scikit-learn. Under 10 usable labels the note says "not enough labels (n)" and still
lists every count. First live run (2026-12-18): not enough labels (0); 77 drafts await review.
Finding: the 37 MIN candidates within 2 km of a scored point are all more than 300 m from a
route point (nearest 691 m) and summit grids have no B0/M1 run, so accepted MIN labels would
all be unusable today. Not changed silently; listed in the backlog for McKinley's choice.

## Phase 5: App v1 (2026-12-18)

**D70. Multipage app (P5-01).** The single file became `app/Home.py` plus six pages in
`app/pages/` (Overview, Peak, Input, Research, Data health, Decisions) and `app/common.py`.
The existing page functions moved unchanged (extracted with `ast`, so nothing was retyped); the
SQL they held moved into `viewer.data` (`peak_ids`, `route_ids`, `region_ids`, `peaks_table`,
`is_empty`, `research_notes`) and `conditions.summary.hourly`, and a test fails if a page
holds SQL. The chosen database lives in `st.session_state["db"]`, a plain key, because
Streamlit drops widget state when the page changes. Peak page: data-age banner, official
forecast link, the P4-02 brief with its evidence, 72 h ridge-top wind (with the transport
threshold line) and hourly snowfall charts, the B0/M1 agreement points, the raw summary, and
the old route explorer for the peak's routes. Input page: four tabs (field observation,
trip-report link, label review, add a route). Data health: coverage, sources, stations and the
run buttons, now also for Avalanche Canada, MIN, stations, label proposal, evaluation and a
daily dry run. Every page ends with the same footer (wording, Avalanche Canada link, data
licences). An empty database shows "This database is empty" with the first steps. The old
entry `app/streamlit_app.py` stays as a three-line shim so the earlier command still works.
Charts keep the purple-blue ramp (D27); no danger-scale colours.

**D71. Exposure map: rank fifths in teal to purple (P5-02).** The Peak page maps the route
points of the stored exposure run (and the peak's summit-grid points, unranked) with pydeck,
which ships with Streamlit, on Streamlit's default CARTO base map (no token, no new
dependency). Colour = the fifth of the M1 rank within the route and window: five steps from
light teal (#cfeae8) through blue to deep purple (#4a1f7a); unranked points are pale
grey-blue. A test classifies each colour by hue, saturation and value and fails on any green,
yellow, orange, red or black family, so the palette cannot pass for the danger scale. The
legend reads exactly "relative exposure to potential wind loading (rank within this route and
window)". The tooltip shows point id, elevation, aspect, landform, M1, B0, rank fifth and data
age. A topographic base layer (contours or hillshade) is McKinley's idea in the backlog and
still needs a decision on tiles and licence; it is not built here.

**D72. Portfolio pack (P5-03).** The overview PDF needs ReportLab, which was never declared, so
it goes in a new `docs` dependency group (`uv sync --group docs`), out of the app and the
package; ReportLab is BSD-licensed. The script now runs with no arguments and finds DejaVu
fonts on Linux or Arial and Consolas on Windows, so the brief's verify command works on
McKinley's PC. README screenshots are crops of the Peak page for North Victoria at
2026-11-09 18:00 UTC, taken with headless Microsoft Edge (no window shown) from the local app
and colour-reduced to keep them small. To make that reproducible the Peak page reads
`?peak=...&as_of=YYYY-MM-DDTHH` link parameters. The app shows the database path relative to
the repository (`data/processed/mountain.sqlite`) so screenshots carry no user folder path.
The map caption now credits OpenStreetMap as well as CARTO. A test checks that every local
README link resolves and web links use https (no network). SPEC section 6 checks are in
`docs/status.md`; two are not met yet (CI on the pushed branches, learning-log entries) and one
partly (exposure results for peaks without a route). The `v1.0.0` tag is proposed to McKinley,
not created. Found while writing the README: the repository has no licence file; listed for
McKinley.

**D73. Summit grids are scored like routes (P5-04).** A peak with no route track on this
computer (Athabasca, Sir Douglas) had no exposure results, so SPEC section 6 check 3 failed.
`peak_terrain` now also stores Sx for the 49 summit-grid points (migration 14:
`peak_point_sx`), and `peak_exposure` scores them with the same B0 and M1 code as route points
(`peak_exposure_scores`, same columns; the rank is within one summit grid and window, never
compared with a route's rank). `mountain exposure all` scores every route and summit grid, and
`mountain daily` does so after the collectors; scoring is not a data source, so it writes no
`source_runs` row and does not change the exit code. The summary keeps the route run where a
peak has one and adds the summit run; the brief speaks for the summit grid only when there is
no route run (so the earlier snapshots are unchanged), naming the aspect and height of the top
points. The comparison marks "exposure results" missing when a peak has neither. The Overview
and Peak pages open at now when a model run was issued in the last 36 h, else at the newest
hour with stored weather, and say which. Summit-grid points are 250 m rings around the summit,
not a travel line: the map caption says so.

**D74. Summit temperature above the 700 hPa height uses a standard lapse rate.** The straight
line from 2 m to 700 hPa was extended above 700 hPa, which turned valley inversions into false
summit warmth: Athabasca on 2026-12-16 19Z (2 m −13.9 °C at 2,607 m, 700 hPa −7.0 °C at 2,967 m)
gave +3.0 °C at 3,491 m, and the brief said the surface may have warmed. Above 700 hPa the
summary now uses the 700 hPa temperature minus 6.5 °C per km (−10.4 °C here). Below 700 hPa
nothing changes. Summary method version `conditions-summary-v2`. Still an estimate from one
model; no summit station checks it. Also fixed: the missing-hours note compared whole model hours
with an `as_of` that had minutes (the CLI default is now), so it said "0 of 24 hours known";
expected hours now count back from `as_of` rounded down to the hour.

**D75. Lead-0 snowfall is filled from the previous published run.** Every HRDPS single run has
no snowfall at lead 0 (312 of 312 stored runs; 0 of 14,664 later hours). Because each hour takes
the newest published run, one hour in six had no snowfall, so snow totals and M1's snow supply
ran about 17 % low (Athabasca 72 h: 14.5 cm before, 16.4 cm after). When the newest run lacks
snowfall for an hour, the next-newest run published by `as_of` supplies it; other variables
still come from the newest run. No look-ahead (tested). M1 version `m1-sx-transport-v6`.

## Phase 6 planning (2026-12-18)

**D76. The mountain network: scope and boundaries (planning interview with McKinley).**
Purpose: a conditions database (snow and wind effect per peak, aspect and time) and a peak and
route catalogue; the same extracted facts serve as research labels. Coverage first: the
11,000ers and the terrain between them, peak list from McKinley's own 11,000ers site,
coordinates from CGNDB checked against the DEM (P5-05, part of the first ship). Collection is
automated and always on, from sources that allow it: open data, Avalanche Canada's API, weather
models, stations, and websites whose terms and robots.txt allow crawling, at most one request
per 5 s per site, faster cadence when a storm is forecast. Storage stays SQLite, adding FTS5 and
sqlite-vec for search by meaning: the data is thousands of reports, one file keeps runs
reproducible and testable on Windows, and statistics, time decay and later ML live in Python
where the methods can be explained; the schema stays portable to PostGIS if scale requires.
Extraction: the P3-02 rules first, then the local model, every fact tied to a quoted sentence,
precision measured per method. Time decay is deferred: it is a hypothesis to test once there
are labels, so every observation keeps its exact time and source and decay is a pluggable
function. This moves a vector index and local-model extraction, out of scope in SPEC section
8 for v1, into Phase 6 at McKinley's request. Not built: agents that log into McKinley's
Facebook or Instagram accounts (Meta's terms forbid automated collection without permission,
it would need his credentials, and it risks his accounts), and scrapers for sites whose terms
forbid it (AllTrails, Mountain Project, Strava, Windy). Social posts he reads can be added by
paste or one-click capture (P6-05). Windy review: `docs/research-log/2026-12-18-windy-review.md`.

**D77. The 11,000ers catalogue (P5-05).** The list is McKinley's own: the 58 peaks of his
11,000ers site. The live site (rockies11000ers.com) only publishes his climbed peaks, so the
full list is read from his site's list file (`src/data/peaks.ts` in
`mckinleytysdal/mckinley-11000ers`). Summit points come from the Canadian Geographical Names
Database (Open Government Licence - Canada), matched by exact name, concise type MTN, inside a
box around the Rockies; Alberta and BC records of the same border peak at the same point are one
point, and two different points for one name stop the build. A CGNDB point marks where the name
is placed, so each is moved to the highest MRDEM-30 cell within 300 m (median move about 80 m).
When higher ground lies within 1 km but over 300 m away, the point is kept and the peak flagged
instead of guessing which summit was meant (often a neighbouring summit of the same massif). The
DEM high point is stored as the summit height with that source named: a 30 m DEM reads sharp
summits low (Huber 3,297 m against 3,368 m published), so the brief's "over 3,353 m" check
became "over 3,000 m, and flagged when well under 11,000 ft" (Cromwell, King George, Murchison,
Twins Tower). Six names get no summit point and are not scored: Crown Peak and West Twin have no
CGNDB record, and Bryce Centre Peak, Goodsir Centre Peak and North Tower, and Stutfield NE2
share their massif's single name point; the main summits of Victoria, Bryce and Goodsir use it.
`mountain status` and the Data health page name the six. Regions are groups for weather
backfill and region holdout: each peak joins its nearest of 13 anchor peaks (three are the
existing regions), so neighbouring peaks always share a region; they are not avalanche forecast
areas. New regions backfill 7 days. The manifest reads the file through `peak_lists`; its own
entries win, so Athabasca, Sir Douglas and McKinley's North Victoria point are unchanged.
Tests that were written for the three study peaks use the manifest without the catalogue
(`tests/core_manifest.py`). API use, measured on the first load (2026-12-19): the 52 peaks and
North Victoria's route sit in 164 HRDPS cells; cell discovery took 49 requests once, and each
model run is 4 requests of up to 50 cells. Open-Meteo counts a multi-location request as
several calls, but even one call per cell, four runs a day is about 660 calls, far under its
free daily limit. A 4-day backfill for one region is 12 requests. First live load (2026-12-19):
52 summit grids with terrain, Sx and B0/M1 scored for the 72 h ending 01:00 UTC, every point
ranked; `mountain daily` all steps ok. 19 summit grids lie outside every one of the 27 forecast
areas Avalanche Canada returned (Lyells, Forbes, Assiniboine, Clemenceau and others); their
summary now says so and points to avalanche.ca instead of advising a rerun. Fixed on the way:
`mountain status` counted 0 exposure runs for every summit grid, and the app checklist said
weather was partial unless exactly 3 regions had it; it now compares with the regions that
have points, and counts scored grids instead of listing 52 of them.

**D78. Which websites the crawler reads, and how (P6-01, 2026-12-19).** A site is crawled only
when its entry in `data/sources/web_sources.toml` says so, after its terms and robots.txt were
read and summarised there with the date. First pass: the ACMG Mountain Conditions Report
(mountainconditions.ca) is allowed. It publishes certified guides' field observations so people
can plan trips; no terms of use or licence page exists (only a privacy policy and a disclaimer),
and robots.txt allows report pages with a 10 s Crawl-delay. Explor8ion is allowed for search and
reference but not AI training (its robots.txt Content-Signal), so its entry forbids sending its
text to any language model; no adapter yet. Not crawled: Mountain-Forecast.com (terms allow one
printed copy and extracts for personal reference, no commercial use without a licence),
meteoblue (sells its data through APIs; the free API needs an account and is non-commercial),
SummitPost and Bob Spirko (terms not found; parked). What those two weather sites offer,
summit-height forecasts from several models, is rebuilt from the same open models through
Open-Meteo instead (P6-07). Every request goes through one polite fetcher: robots.txt is obeyed
and an unreadable one refuses the host; at least 5 s between requests to a host, or the site's
Crawl-delay if longer; a User-Agent that names the project and links to it; every request logged
in `web_fetches`. From each report only the link, title, type, location line, guide name as
published, date and map point are stored, plus facts found by the P3-02 phrase rules with a
quote of at most 200 characters; the page itself stays in git-ignored `data/raw/web/`. A fact's
peak is a catalogue peak named in the quote, else one named in the title or location, else the
nearest summit within 5 km of the report's point, else none; how it was matched is stored.
MCR's list page shows only the newest 9 reports and has no paging, so `--history N` walks older
report ids at the same 10 s pace. Crawl interval ("faster in storms", D76): daily, and every 6 h
when the newest HRDPS run shows 10 cm of snowfall in 24 h in any cell or a 60 km/h wind at
700 hPa; `mountain web crawl --if-due` is meant for an hourly scheduler, which is not turned on.
First live crawl (2026-12-19): 51 requests over about 18 minutes stored 49 reports (the 9 on
the list page and 40 older ids, back to 2026-09) and 5 wind facts. Most MCR reports lie outside
our peaks (Rogers Pass, Kokanee, the Cariboos); they are kept as metadata with no peak. The
first run wrote the crawl's start time on every `web_fetches` row; fixed to the time each
request finished.

**D79. Summit-height forecasts from four open models (P6-07a, 2026-12-19).** meteoblue and
Mountain-Forecast both show a mountain's weather at summit height from several models. The
same models are open: Open-Meteo serves ECMWF IFS, GFS, ICON and GEM on pressure levels with
each level's height. Every summit is fetched on the 850, 700, 600 and 500 hPa levels (about
1,450 m to 5,500 m here), 10 peaks per request: 52 summits take 6 requests and under 5 s.
Values at a height are interpolated between the two levels around it: temperature linearly,
wind through its east and north components so directions either side of north average to
north. Freezing level is derived from each model's own profile, because ECMWF and GEM give
none through this API; below the 850 hPa level or above 500 hPa it is reported as out of
range, not extrapolated. The four models are shown side by side with their range: a wide
range means they disagree, which is uncertainty in the forecast, not a property of the
mountain. These are free-air values; nothing is downscaled to slopes, and the M1 index still
uses HRDPS. Peak page colours are a neutral categorical set, nothing like the danger scale.
First live fetch: Mount Robson at 3,902 m, the four models within 2 C of each other and 45 to
70 km/h west wind, freezing level below 1,400 m in all four.

**D80. Explor8ion trip reports, for search and reference only (P6-02, 2026-12-20).** Explor8ion
(explor8ion.com, Vern Dewit's ~930 Rockies trip reports since 1999) is the second web source.
Its robots.txt allows every path but `/search/` and sets `Content-Signal: search=yes,
ai-train=no, use=reference`; the footer says "Copyright Vern Dewit". Search, as the signal
defines it, is an index of links with short excerpts; that is what we keep: link, trip date,
place, activity, author, and the facts the P3-02 phrase rules find with a quote of at most 200
characters. The text is never stored and never sent to a language model (`ai_extraction =
false`), so P6-03 must skip this source. Python's `robotparser` honours only the first
`User-agent: *` group of a robots.txt, and this file has two; the adapter never asks for
`/search/` (the second group's only rule) and a test checks it. The site gives no Crawl-delay; the
registry keeps 10 s. A trip's date is the day of the climb, so it goes in a new
`web_reports.observed_date` column (migration 17), apart from `published_date` (the site shows
none; MCR's date stays a post date). The trip list `/trips/` is one page with every trip and its
date, so a regular crawl reads only trips from the last 60 days not yet stored, and
`--history N` reads older ones newest first. The map point is the centre of the author's Gaia
GPS track link (route area, not the summit), so a peak named in the title or quote wins over the
nearest-summit match. Shared adapter code moved to `web/store.py`; MCR behaves as before.
SummitPost was rechecked: `/terms-of-use/`, `/terms/` and `/legal/` return an empty page, so it
stays parked; Bob Spirko is unchanged.
Live run (2026-12-20): one full crawl with `--history 1000` read the trip list and 934 trips
(1999-06-15 to 2026-10-31) in 945 requests at about one page every 20 s. Seven pages failed when
the home network dropped (DNS errors), so the command exited 1; a second run fetched them, because
the crawl reads only trips not yet stored. 678 trips carry a map point. After a reparse with the
v2 rules (no new requests), the phrase rules found 198 facts in 173 trips: 174 loaded, 21
scoured, 3 mixed. Only 29 facts are tied to a peak, across 19 of our peaks; most trips are on
peaks outside the list. A spot check of 15 random facts found 13 about snow and 2 not (a canoe
that "drifted", a pillow), so roughly one Explor8ion fact in seven may be noise until someone
reviews them. The rules are left as they are; exploratory numbers, not a precision estimate.

**D81. Search is SQLite FTS5 over what is stored; search by meaning waits (P6-04, 2026-12-20).**
D76 planned FTS5 plus sqlite-vec embeddings from a local model. FTS5 is built: one virtual table
(migration 18) holding peaks, web reports, MIN reports and observations, each with its title,
place, author and the quotes behind its facts, Porter-stemmed ("load" finds "loading") with
accents ignored. Every word of a query must appear; a trailing `*` is a prefix; the words are
quoted before they reach FTS5, so no query can be an operator or a syntax error. Results rank by
BM25 with titles weighted 3 to 1. The index is a rebuildable copy, not a source: it is rebuilt
whenever a signature of the source tables' counts and newest times changes, which takes well
under a second at today's size (about 400 rows live, a few thousand once Explor8ion is read), so
it never goes stale and needs no scheduler. Embeddings are deferred, for three reasons: report
text is never stored (D78), so a vector index would only hold titles and 200-character quotes,
where stemmed words already find what matters; Explor8ion's text may not go to a model at all
(D80); and no embedding model is installed in LM Studio yet. When P6-03 reads the full text of
model-allowed sources, embeddings of that text (not the text) can be added; at a few thousand
rows, plain cosine similarity over stored vectors with numpy is enough, so sqlite-vec is not
needed until the corpus is far larger.

**D82. Meteogram, hour slider and temperature profile on the Peak page (P6-07b, 2026-12-20).**
Three items from the Windy review, from the four-model data of P6-07a, no new source. Freezing
level is drawn in metres against a dashed summit line, because Windy's airgram shows it in
pressure units, which its own users find hard to read. When a model's freezing level is below
its lowest level (850 hPa, about 1,300 to 1,450 m) or above its highest, it is left out and
counted in one sentence ("known for 0 of 160 model-hours; in 160 it is below ..."), not drawn at
a guessed height; in midwinter that is every hour, so no freezing-level chart is drawn at all.
Snowfall is shown as each model's running total from the first hour shown, which answers "how
much by when" better than hourly bars, and is labelled as a model estimate, not a measured depth.
The hour slider picks one forecast hour: a table of all four models, and a temperature profile on
the four pressure levels at each model's own level heights, with the summit and 0 C dashed, so
an inversion (a cold valley under a warmer ridge) is visible. Colours are the same neutral
categorical set as P6-07a. Wind particles (item 5) need a map-library and data-serving decision
and are left in the backlog's Ideas.

**D83. Posts captured by hand: text private on this PC, facts in the database (P6-05,
2026-12-20).** D76 rules out logging into Facebook or Instagram. A capture is McKinley pasting a
post he is reading, with its link, author as shown and dates if he has them. The data rules say
other people's reports are kept as link, date, author and extracted facts, never copies; so the
pasted text goes only to git-ignored `data/raw/captures/` (like raw web pages, D78), and the
database keeps the metadata and the P3-02 rule facts with quotes of at most 200 characters. The
same text pasted twice is one capture (keyed by its SHA-256), so a rerun updates it. A fact's
peak is one named in its quote, else the peak McKinley picked (stored as `given`), else none.
Search indexes the platform, author, note and quotes, never the pasted text. Screenshots and a
one-click browser capture are left out: the first needs a local vision model (P6-03), the second
a small local endpoint or browser extension, which is a separate decision. Nothing in this
module sends text anywhere; P6-03 decides how the local model reads captures.

**D84. A local model proposes facts; a quote it cannot show is dropped (P6-03, 2026-12-20).**
D76 put the phrase rules first and a local model second. The model is `openai/gpt-oss-20b` in
LM Studio on this PC (default; any LM Studio model can be named), asked at temperature 0 for a
JSON list of facts (label, exact quote, aspect, place) through a JSON-schema response format.
The client refuses any address but localhost, so no text leaves the PC. A fact is kept only if
its label is one of the four and its quote, with whitespace and curly quotes normalised, is in
the text and 8 to 200 characters long; anything else is a fact the model made up or garbled, and
is dropped and counted. The text is sent between markers with an instruction that it is data, as
web pages and posts can hold text aimed at a model. Only sources whose registry entry allows a
model are read (today the Mountain Conditions Report) plus captures (D83); Explor8ion never is
(D80), and a test checks it. Every read is logged with its status and time, keyed by the text's
hash, the model and the prompt version, so a rerun skips what was read and a new prompt or model
reads everything again. Precision is measured per method on a hand-checked sample drawn with a
fixed seed (`mountain extract sample`), with a Wilson 95 % interval, because a handful of checks
gives a wide range. First live run (2026-12-20): 46 cached MCR reports in 121 s, 7 facts proposed,
6 kept, 1 dropped for a quote not in the text; the rules found facts in 4 of the 46 reports, the
model in 4, both in 3. Spot check: the model found "wind deposited snow in runnels" that the
rules miss, and wrongly labelled a surface-hoar sentence as wind-affected; so model facts are
proposals, not labels, until McKinley's marks give a precision. Correction to D81: LM Studio
does have an embedding model installed (`text-embedding-nomic-embed-text-v1.5`); the other two
reasons for deferring embeddings stand.

**D85. Share the desktop batch queue when present (2026-12-21).**
Daily collection, weather backfill and terrain computation request the disk slot.
Local model extraction requests the GPU slot. A Windows helper receives a job ID and
control messages only. It holds the lease and checks pressure between steps, windows,
terrain units or model inputs. This prevents overlapping heavy work on the owner's PC.
An active call finishes before the next check. No additional dependencies, remote
requests, timer changes or new data fields. A standalone installation without the helper
uses the original path. An interrupted helper stops the batch at the next check.
Dry runs and library calls remain independent. Verified with offline CLI tests and a
desktop checkpoint probe with the work replaced by a stub.

**D86. A topo map that scores every terrain cell (P6-08, 2026-12-24).**
McKinley offered three directions: a frontend, topo maps, or AI predictions from terrain. The
topo map was built because it serves all three. A trained model was not: there are 0 reviewed
labels, so a fitted weight could be neither learned nor tested (M2 stays an upgrade). What is
predicted instead is M1 itself, computed for hours that have not happened yet.
*Scores.* B0 and M1 run on every 30 m cell of a peak's DEM window (about 7 x 9 km and 60,000 to
90,000 cells, about 1 s) instead of 49 summit-grid points. The code is a grid version of the
scalar functions, and tests compare the two cell by cell. Cells within 300 m of the window's edge
are left out, because part of their upwind ground is missing. Each cell takes the weather cell of
its nearest summit-grid point, so borders between model cells can show as straight edges.
Nothing is stored: maps are recomputed from the database, so there is no new table.
*Calm ground is not ranked.* The first version drew valley floors as "middle fifth": the wind
never passed the threshold there, so all shared a score of zero. Ranks now cover only cells where
snow could have moved in the window; the rest is uncoloured. `index.relative_rank` is unchanged.
*Windows.* Last 72 h, next 24 h, and 24 to 48 h, from runs published by the as-of time. Past hours
without such a run fall back to the stitched archive, as everywhere else, and the page says so.
Forecast windows are tagged "Forecast". Each shows hours covered, hours above the threshold at the
summit, peak wind, model snowfall and data age, because a rank alone hides how much wind there was.
*Compass.* For any wind direction the browser ranks Sx alone. It is labelled "What if" and says
that wind speed and snow are not in it.
*Base map.* NRCan Toporama (WMS, Open Government Licence - Canada 2.0) is the topo sheet. The 3D
shape and shading come from the open Terrain Tiles on AWS and feed no score. Contours and click
readings come from our MRDEM-30 window. This settles the "which tiles, which licence" question in
the backlog's Ideas.
*Frontend.* One HTML page with MapLibre GL JS 5.24.2 (BSD-3) from a CDN, pinned with a checksum;
no Python dependency is added (contourpy comes with matplotlib). Streamlit embeds the page and
`mountain topo export` writes the same page to a file, which makes it a start for a hosted site
(roadmap v4). The map needs the internet. The tile servers see which area is viewed; nothing from
the database is sent. An exported file does hold report titles, dates and links within 15 km, so
exports stay in git-ignored `data/processed/reports/`.
*Review.* Codex (gpt-6.3-astra) reviewed the diff and reproduced ten faults, all fixed with tests
where the code is Python. The ones that changed results: scores are sums over hours, so a weather
cell with more stored hours ranked higher for that alone (now only hours every cell has are
summed); missing wind was drawn as calm (now "no weather"); reports from later the same day, or
published after the as-of time, showed on past maps; and rounding moved about 1% of cells into the
next fifth. The share of stitched archive hours, fresh-snow history included, is now stated on the
page. The scalar `features.bilinear` let a missing neighbour with zero weight spoil a height; it
is fixed too, and no stored value changes because none of the 104 stored DEM files has a hole.
*Labels.* 37 MIN candidates lie inside the scored terrain; 14 of them are loaded or scoured, all
from December 2025 to February 2026, for which no weather is stored yet. Scoring labels on terrain
cells would close the distance gap of D69, once they are reviewed and that weather is backfilled.
It changes what a label's rank is measured against, so it waits for McKinley's choice.

**D87. M1 v7: 10 m wind when 700 hPa is below the model ground, and equal hours for every point
(2026-12-24).** Two faults, found when the topo maps of Kitchener and Snow Dome kept only 26 of 72
hours. (1) In low pressure the 700 hPa level sank to about 2,840 m, below the model ground of two
high cells (2,900 and 2,918 m), and `blend_weight` dropped those hours: about 0.9% of all stored
cell-hours, and the ones with low pressure. They now use the 10 m wind. That makes no jump: over
the stored hours of cells above 2,500 m, the median ratio of 700 hPa to 10 m speed is 1.00 with
the level below ground and 1.00 to 1.01 when it is up to 50 m above, with 1 degree between the
directions. (2) M1 is a sum over hours, so points in a cell with more usable hours ranked
differently for that alone. The stored rankings now blank any hour that not every cell of the
target has (`equal_hours`, shared with the topo map); a point without any usable hour gets no
score instead of zero. Version `m1-sx-transport-v7`. Scores stored with v6 (18, 19 and 25
December) were rescored: Snow Dome changed most (rank correlation with v6 of 0.60 and 0.91),
Kitchener little (0.99), no other target moved by more than 0.04. The October and November runs
keep v5, as their reports say. No station cell is affected, so docs/stations.md stands.
*Limit.* Snow Dome's summit is about 550 m above its model ground, and with 700 hPa at or below
that ground the model offers only near-surface wind there. Its summit wind is probably too low
(0 of 72 hours above 25 km/h on 25 December, against 33 at Kitchener). A higher pressure level
would be needed.

**D88. A basic website of plain files, and the scores plotted against the terrain (P6-09,
2026-12-24).** `mountain site build` writes a start page with all peaks and one topo map page for
each (about 1 minute and 200 MB for 52 peaks, in git-ignored `data/processed/site/`). Plain files
were chosen over a web framework: nothing to run or install, and the same files can be hosted
later. Entering observations stays in the Streamlit app.
*Plots.* For each aspect, 200 m elevation band and slope band: the share of its ranked cells in the
highest fifth of M1. If a feature made no difference every bar would be 20%, so that line is drawn.
Shares were chosen over cell counts because a map has more ground on some aspects than others.
Bands with fewer than 50 cells (4.5 ha) are left out. The bars describe what M1 computes from Sx,
height and wind. They are not evidence of where snow is; that still needs reviewed labels.
*Start page.* Peaks are coloured by the share of hours with summit wind above the threshold. Unlike
M1 ranks, which hold within one map only, that compares between peaks. Where the model had no wind
level above its own ground (D87), the hours are marked "likely too low".

**D89. MIN moved, and the collector did not notice (P6-10, 2026-12-24).** The endpoint
`/min/en/submissions` held 5 reports for 1 October to 24 December 2026; Avalanche Canada's own list
page showed 198 for the last week alone. New reports (data schema 3, since 2026-10-22) are only in
`/min/submissions`, which also returns the older winters, with every field in the list answer. So one
request per 31 days replaces a list request plus one request per report (505 requests for a winter
became 7). The failure was silent because an empty list was treated as a quiet week. An empty window of
a week or more from December to March is now an error, and an unknown answer shape stops the step.
Schema 3 gives the day but not the hour, so `observed_utc` is noon in Alberta (19:00 UTC), or the time
of posting if that came first the same day. Two field rules were added: "wind loading" ticked as an
instability sign, and an avalanche whose problem is ticked as wind slab. Both only propose `loaded`.
Last winter had been collected when the project had 3 regions, so it was collected again for all 13.
Stored now: 1,568 reports from four winters and 1,436 label candidates, 233 of them within reach of a
peak or route point (165 candidates before). A caution for scoring: people report loaded slopes
far more often than scoured ones, and they report from where they ski.

**D90. Always-on collection runs as one service on the desktop (design, 2026-12-24).** Full design:
`docs/always-on.md`. McKinley chose: start with Windows, once it is built and tested; the order of the
big additions (full weather grid, satellite, reports) he decides later. Chosen without asking: one
Python process with a job table instead of many Windows tasks, because per-website spacing, storm
rhythm and catch-up need one place that knows what ran; SQLite in WAL mode instead of a database
server; grids in GeoTIFF files, not database rows (712,416 rows for one winter at 164 cells took about
240 MB; the full grid has 46,740 cells). Data goes on D:, the 1 TB Kingston. McKinley
chose that drive and had its old Linux partition erased on 2026-12-25; it is now empty NTFS. Every hour
of every run is kept (65 GB a year measured), and the nightly backup goes to C:, a different drive.

**D91. The always-on service and the three additions, built (P6-11 to P6-16, 2026-12-25).** McKinley
asked for all of it, installed. *Service.* Each job is its own hidden process running one `mountain`
command, so a crash or a hang cannot reach the others; one job per website at a time; a lock that
Windows frees if the service dies. Task Scheduler starts it at log-in and looks every 10 minutes
whether it still runs. `tests/test_daily.py` now allows schedule code in that one module only.
*Data on D:.* `data/raw`, `data/processed` and `data/logs` are folder links to `D:\MountainData`: no path
in the code changed, and a missing drive gives an error, not an empty database. All 3,645 files were
compared by checksum. *Weather grid.* 34 fields, 7 pressure levels, 49 to 54 N. Checked against
Open-Meteo's own copy of the same run at all 164 cells: 700 hPa speed within 0.4 km/h, direction within 2
degrees and 2 m temperature within 0.1 C for 95% of cells. `pika` (BSD) is new: ECCC asks regular
users to use its AMQPS announcements, and Python has no AMQP of its own. The M1 score does not use the grid
yet; using levels above 700 hPa for high summits (the limit in D87) changes the method and needs its own version
and check. *Satellite.* Snow is NDSI of at least 0.4. Thin cloud that the image's own mask missed was
called bare ground on Athabasca (5% of the window, 8 April 2026); bright pixels that are not snow
are now masked. The 0.35 limit was chosen by eye, and accuracy has not been measured. Results are not
labels. *Reports.* No new website was cleared (three more checked). The larger gain was at home: the local
model had read 49 texts, and 1,568 stored MIN reports have comments, so it now reads those too. The
text stays on this PC.

**D92. Facebook, Instagram, SpotWX and Mountain-Forecast (2026-12-25).** McKinley asked again whether
a local model could read Facebook and Instagram through his own login. Not built: Meta's terms forbid
automated collection without permission, whichever program or model does it, and the account at risk is
his. Open routes: pasting a post he is reading (`mountain capture`, D83), and Meta's Content Library,
which is for researchers at a university and needs an application. SpotWX's terms forbid scraping
without permission but offer API access on request; Mountain-Forecast allows personal reference only.
Both are linked from the peak pages, and the same kind of data comes from ECCC and Open-Meteo.

**D93. Audit and hardening pass (2026-12-25).** McKinley asked for a cleanup that keeps behaviour. Scores,
summaries, parsed web pages and forecasts of the old and new code were compared on a copy of the real database
and are identical, so no method version changed. *No time decay was added.* The request named "time-decay
scoring"; D76 left it for later, and that stands. What exists (72 h window, 72 h fresh snow, 3 h publication
lag) got tests at its edges. *Bad input.* One malformed MIN report, forecast, station hour or model location
used to end or empty a whole run; now it costs one record and one error line. Website refusals and unreadable
pages are now in `web_fetches`; before, the log row was rolled back with the failure. Short server trouble is
tried again. *Times.* An as-of time in another zone was read as if it were UTC, which moved the window by hours;
it is now converted, and a time without a zone is refused. Settings the formulas cannot use (threshold 0,
window 0) are refused by name. *Database.* Six programs opening a new file at once all failed; each schema step
now takes the write lock and checks the version again inside it. Migration 23 adds triggers, because SQLite
cannot add a CHECK to an existing table without rebuilding it. Its index starts with `issue_time_utc` on
purpose: one starting with `product` made the scoring query 40 times slower (8 ms to 320 ms). It adds about
60 MB to a 455 MB file and takes about 5 s once. *Layout.* `cli.py` became a package, the schema moved to `schema.py`,
and `exposure/index.py` was split into weather, methods and running. No new dependency. CI (`ci.yml`, before: `tests.yml`) now also
runs `ruff check` with rules that find mistakes only, no style rules. Ruff runs through `uvx` at a pinned version,
so it is not a project dependency.

**D94. A save button in the browser, not a scraper (P6-17, 2026-12-25).** Automated collection from
Facebook and Instagram stays out of scope: the posts belong to other people, some are in private
groups, and the platforms forbid it. Built instead: an extension that saves the text the user has
selected when they click it. It asks the browser for the clicked tab only (`activeTab`), has no
website permissions, and never scrolls or opens anything. It writes a file to Downloads, and the
service imports it, so no network port is opened and saving works while the service is off. Links lose
their tracking codes. Author and dates are left empty instead of guessed. Captures are read by the
local model, so text from a collected site that forbids that (Explor8ion) is now refused as a capture,
pasted or clicked. Checked in Brave without a window on an invented feed page; not checked on Facebook
or Instagram themselves.
