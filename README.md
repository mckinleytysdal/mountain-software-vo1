# Mountain Software

A public research project. It tests whether weather history, terrain from a
DEM, and dated human observations explain where wind loads snow and where it
scours it on Canadian Rockies peaks, better than a simple aspect-versus-wind
rule. v1 adds data aggregation, user input and plain-language interpretation.
It started with three study peaks (Mount Athabasca, Mount Victoria North, Mount Sir Douglas)
and now covers 52 of the 58 Canadian Rockies 11,000ers as scored summit grids; the other six
need a summit point first ([decision D77](docs/decisions.md)).

**What it is:** evidence synthesis. It ranks points on a route by *relative
exposure to potential wind loading* within one route and one 72-hour window,
and shows the evidence, data age and uncertainty behind every statement.

**What it is not:** a hazard rating, an official warning, a verified
observation, or advice on whether to enter any terrain. For avalanche
conditions read the official
[Avalanche Canada forecast](https://avalanche.ca/forecasts).

![Peak page: conditions brief with numbered evidence](docs/img/peak-brief.png)

![Peak page: 72 hours of ridge-top wind and model snowfall](docs/img/peak-charts.png)

![Peak page: route points coloured by relative exposure, teal (low) to purple (high)](docs/img/peak-map.png)

*North Victoria, 72 hours ending 9 Nov 2026 18:00 UTC, as the local app shows
it. The map colours are fifths of a rank within this route and window, in a
palette tested to avoid the avalanche danger-scale colours. Base map ©
OpenStreetMap contributors, © CARTO.*

## Results so far (exploratory)

- **The research question is not answered yet.** The scoring harness
  (`uv run mountain evaluate`) runs and reports "not enough labels (0)": no
  observation labelled "loaded" or "scoured" has been reviewed yet. 165 label
  candidates from Avalanche Canada field reports wait for review, and the
  nearest of them is about 700 m from a route point, beyond the 300 m link
  distance ([research log](docs/research-log/2026-12-18-b0-vs-m1.md),
  decision D69 in the [decision log](docs/decisions.md)).
- **The weather model's 10 m wind under-reads ridge wind.** Against three
  ridge-top stations over about 2,160 hours each, a height-weighted blend of
  10 m and 700 hPa wind had the smallest typical error at all three
  ([station notes](docs/stations.md)). Three stations and one autumn are a
  small sample.
- **The wind source drives the ranking.** Changing the shelter distance,
  threshold or exponent kept the ranking (rank correlation 0.86 to 1.00);
  changing the wind source did not (0.18 to 0.35).
- **The terrain index (M1) ranks points differently from the aspect rule
  (B0)** (median rank correlation 0.08 to 0.37 by route). Whether either is
  closer to what people saw is untested.

Every finding, and every approach that failed, is in the
[research log](docs/research-log/) and the [decision log](docs/decisions.md).

## How to run

Windows PowerShell or any shell, with [uv](https://docs.astral.sh/uv/):

```bash
uv sync --group app                  # install, including the app
uv run pytest -q                     # full test suite, no network needed
uv run streamlit run app/Home.py     # local app: Overview, Peak, Input, Research, Data health, Decisions, Search, Topo map
```

The app works on an empty database and says what to load first. Pipeline
commands (`uv run mountain --help` lists them all):

```bash
uv run mountain routes load          # routes and summit-point peaks from the manifest
uv run mountain weather cells        # model grid cell of each point
uv run mountain weather backfill     # archive weather for the manifest windows
uv run mountain terrain compute      # DEM terrain features and wind shelter
uv run mountain topo export --peak athabasca   # 3D topo map with every terrain cell scored, as one HTML file
uv run mountain site build           # website: all peaks on one page, a topo map page for each
uv run mountain avcan forecasts      # Avalanche Canada forecasts and areas
uv run mountain avcan min --since 2026-12-01   # field reports (wind fields only)
uv run mountain stations collect     # ridge-top stations
uv run mountain daily                # every collector once (not scheduled)
uv run mountain exposure run --route north_victoria --as-of 2026-11-09T18:00
uv run mountain conditions brief --peak victoria_north --as-of 2026-11-09T18:00
uv run mountain conditions compare --as-of 2026-11-09T18:00
uv run mountain labels propose       # label candidates from field reports, for review
uv run mountain evaluate             # B0 vs M1 against reviewed labels
uv run mountain status               # coverage and freshness
```

The overview PDF ([`docs/mountain-software-overview.pdf`](docs/mountain-software-overview.pdf))
is rebuilt with `uv sync --group docs` and `uv run python scripts/make_overview_pdf.py`.

The database is `data/processed/mountain.sqlite` (git-ignored). Raw API
responses go to `data/raw/` (git-ignored).

## Project documents

- [`SPEC.md`](SPEC.md): v1 spec (what is being built and why)
- [`docs/status.md`](docs/status.md): v1 done checks, each with how it was checked
- [`docs/architecture.md`](docs/architecture.md): packages, tables, data flow
- [`docs/decisions.md`](docs/decisions.md): every build decision and why
- [`tasks/backlog.md`](tasks/backlog.md): ordered work, one brief per task
- [`docs/roadmap.md`](docs/roadmap.md): phases and the upgrade timeline
- [`docs/weather-data.md`](docs/weather-data.md): what the weather APIs give, including issue-time limits
- [`docs/literature.md`](docs/literature.md): parameter sources
- [`docs/needs-from-mckinley.md`](docs/needs-from-mckinley.md): open questions
- [`CLAUDE.md`](CLAUDE.md) / [`AGENTS.md`](AGENTS.md): working rules for coding agents

## Limits

- Labels are the bottleneck: until reviewed labels exist, no claim that M1
  beats B0 (or the reverse) is supported.
- Weather comes from one model (HRDPS, 2.5 km grid), whose ground sits far
  below the ridges; ridge wind is estimated, not measured.
- Before April 2026 only stitched archive values exist, so their issue time,
  and the data age, is unknown.
- Peaks without a route on this computer are scored on a 49-point summit grid (rings
  around the summit), which is coarser than a route and not a travel line.
- Surface type (glacier, rock, snow cover) is not modelled.

## Data and licences

- Route tracks: see [`data/routes/manifest.toml`](data/routes/manifest.toml).
  Only McKinley's own North Victoria track is committed; third-party GPX files
  are never committed.
- Weather data by [Open-Meteo.com](https://open-meteo.com/) (CC BY 4.0, free
  tier is non-commercial), from Environment and Climate Change Canada's HRDPS
  model.
- DEM: NRCan MRDEM-30 (Open Government Licence - Canada 2.0). Contains
  modified Copernicus GLO-30 data.
- Avalanche Canada forecasts and Mountain Information Network reports: shown
  as links with the facts used, never republished; raw responses stay local.
- Station statistics derived from Avalanche Canada, Parks Canada and
  Kananaskis Country data; only summary statistics are published.
- Map tiles © OpenStreetMap contributors, © CARTO.
- Code: no licence file yet, so default copyright applies; choosing one is an open item for McKinley.
