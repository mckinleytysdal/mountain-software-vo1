# Mountain Software

**Where does wind load snow on a peak, and where does it scour it?** A research pipeline that combines weather,
terrain and dated reports by people for the Canadian Rockies, and tests whether they answer that better than a
simple aspect-versus-wind rule.

**Stack:** Python 3.12 · SQLite · NumPy and SciPy · Rasterio · Streamlit · pytest · uv · GitHub Actions

**Engineering highlights**

- **No look-ahead.** Every score uses only model runs that were already published at the chosen time, and stores
  its settings, data age and method version.
- **One bad record costs one record.** Collectors have time limits and retries, report what they skipped, and can
  be rerun without duplicates.
- **A database that upgrades itself.** Numbered schema steps, each in one transaction, also when several programs
  open the file at once.
- **Tests without the internet.** About 770 tests run on small saved responses. Some guard the wording, the data
  rules and the diagrams on this page.

52 of the 58 Canadian Rockies 11,000ers are scored; the other six need a summit point first
([decision D77](docs/decisions.md)). Whether the method beats the simple rule is
[not answered yet](#results-so-far-exploratory).

**What it is:** evidence synthesis. It ranks points on a route or summit by *relative exposure to potential
wind loading* within one place and one 72-hour window, and shows the evidence, data age and uncertainty
behind every statement.

**What it is not:** a hazard rating, an official warning, a verified observation, or advice on whether to
enter any terrain. For avalanche conditions read the official
[Avalanche Canada forecast](https://avalanche.ca/forecasts).

**On this page:** [how it works](#how-it-works) · [the score](#the-score) · [the database](#the-database) ·
[folders](#folders) · [how to read this repo](#how-to-read-this-repo) · [set up, run, test](#set-up-run-test) ·
[results so far](#results-so-far-exploratory) · [limits](#limits)

![Peak page: conditions brief with numbered evidence](docs/img/peak-brief.png)

![Peak page: 72 hours of ridge-top wind and model snowfall](docs/img/peak-charts.png)

![Peak page: route points coloured by relative exposure, teal (low) to purple (high)](docs/img/peak-map.png)

*North Victoria, 72 hours ending 9 Nov 2026 18:00 UTC, as the local app shows
it. The map colours are fifths of a rank within this route and window, in a
palette tested to avoid the avalanche danger-scale colours. Base map ©
OpenStreetMap contributors, © CARTO.*

## How it works

Every source takes the same four steps: **fetch, parse, store, score**. Collectors know nothing about
scoring, and the scoring maths knows nothing about the internet or the database.

```mermaid
flowchart TB
    subgraph S["Sources"]
        WX["Weather models<br/>Open-Meteo, ECCC"]
        DEM["Elevation model<br/>NRCan MRDEM-30"]
        WEB["Trip and condition reports<br/>websites, MIN"]
        AVC["Avalanche Canada<br/>forecasts, stations"]
        GPX["Tracks and<br/>summit points"]
    end

    subgraph C["1. Fetch and 2. parse"]
        F["fetch<br/>time limit, retry,<br/>robots.txt for websites"]
        RAW[("data/raw<br/>pages and responses,<br/>kept as received")]
        P["parse<br/>one bad record is reported,<br/>the rest go on"]
    end

    DB[("3. SQLite<br/>numbered schema steps,<br/>checks, no duplicates")]

    subgraph X["4. Score"]
        W["exposure/weather.py<br/>only what was known then"]
        M["exposure/methods.py<br/>B0 and M1"]
        W --> M
    end

    subgraph O["Show"]
        APP["Streamlit app"]
        SITE["website and topo maps"]
        CLI["mountain ... commands"]
    end

    WX --> F
    WEB --> F
    AVC --> F
    DEM --> T["terrain/<br/>slope, aspect, shelter"]
    GPX --> R["routes.py, catalogue/<br/>points to score"]
    F --> RAW
    F --> P
    P --> DB
    T --> DB
    R --> DB
    DB --> W
    M -->|"scores + how they were made"| DB
    DB --> O
```

What happens when something goes wrong:

| Problem | What the run does |
|---|---|
| A server is busy or the connection drops | waits and tries again, then reports it; websites get one more try at the same slow pace |
| One report, station hour or forecast is malformed | skips that record, writes an error line, keeps the others |
| A website says no (robots.txt) | stops that website and records the refusal |
| A page changed so that nothing can be read | reports it, so "no new reports" and "cannot read the reports" look different |
| The same data arrives twice | the row is updated, never duplicated |

Every collector run leaves one row in `source_runs`: when it ran, how many rows it wrote, and what failed.

## The score

Two methods are compared. **B0**, the baseline, is the share of hours a slope faced away from the wind.
**M1** adds terrain and snow supply. For each hour with wind above 25 km/h:

```mermaid
flowchart LR
    A["72 hours that were<br/>published by the chosen time"] --> B["wind at the point's height<br/>10 m and 700 hPa mixed"]
    B --> C["transport q<br/>(wind / 25)<sup>4</sup> - 1"]
    S["fresh snow of<br/>the last 72 h"] --> D["snow supply<br/>0.2 to 1"]
    D --> C
    C --> E{"sheltered from<br/>this wind?"}
    E -->|yes| L["loading += q x shelter"]
    E -->|no| K["scour += q x exposure"]
    L --> N["net = loading - scour"]
    K --> N
    N --> R["rank 0 to 1<br/>within this route or summit"]
```

- **Time.** There is no gradual time decay. Weather counts fully inside the window and not at all outside it,
  and snowfall counts as fresh for 72 hours. A decay curve waits until there are reviewed labels to test it
  against ([decision D76](docs/decisions.md)).
- **No look-ahead.** A model run counts only from three hours after its issue time, when it was really available.
- **Missing is not zero.** An hour without wind is left out. A point with no usable hour gets no score.
- **Time zones.** Everything is stored in UTC. A time without a time zone is refused.

## The database

One SQLite file, `data/processed/mountain.sqlite`. [`schema.py`](src/mountain_software/schema.py) builds it in
numbered steps, so an older file is brought up to date when it is opened. These diagrams show the main tables
and columns. `tests/test_readme_links.py` compares them with the real schema.

**Places, weather and scores**

```mermaid
erDiagram
    regions ||--o{ peaks : contains
    regions ||--o{ routes : contains
    peaks |o--o{ routes : "is climbed by"
    routes ||--o{ route_points : "every 250 m"
    peaks ||--o{ peak_points : "summit grid"
    route_points ||--o{ terrain_features : "slope, aspect"
    route_points ||--o{ route_point_sx : "shelter per wind direction"
    route_points ||--o{ route_point_cells : "lies in"
    weather_cells ||--o{ route_point_cells : covers
    weather_fetches ||--o{ forecast_snapshots : "came from"
    weather_cells ||--o{ forecast_snapshots : "hour by hour"
    route_points ||--o{ exposure_scores : "B0 and M1"
    peak_points ||--o{ peak_exposure_scores : "B0 and M1"

    peaks {
        TEXT peak_id PK
        TEXT region_id FK
        REAL summit_lat
        REAL summit_lon
    }
    route_points {
        TEXT route_id PK
        INTEGER seq PK
        REAL lat
        REAL lon
    }
    forecast_snapshots {
        INTEGER snapshot_id PK
        INTEGER cell_id FK
        TEXT issue_time_utc "when the model started"
        TEXT valid_time_utc "the hour it describes"
        REAL wind_speed_700hpa_kmh
        REAL snowfall_cm
    }
    exposure_scores {
        TEXT route_id PK
        INTEGER seq PK
        TEXT method PK "B0 or M1"
        TEXT method_version PK
        TEXT as_of_utc PK "end of the window"
        REAL raw_score
        REAL relative_index "0 to 1"
        TEXT inputs_json "settings and data age"
    }
```

Summit grids have the same helper tables as routes: `peak_terrain_features`, `peak_point_sx` and
`peak_point_cells`.

**Reports by people, and what is read from them**

```mermaid
erDiagram
    data_sources ||--o{ source_runs : "one row per run"
    data_sources ||--o{ web_fetches : "every request"
    data_sources ||--o{ web_reports : publishes
    web_reports ||--o{ web_facts : "says about wind"
    peaks |o--o{ web_facts : "is about"
    regions ||--o{ min_submissions : contains
    min_submissions ||--o{ label_candidates : proposes
    observations ||--o{ observation_evidence : "is backed by"

    web_reports {
        TEXT url PK
        TEXT source_id FK
        TEXT published_date "when it was written"
        TEXT observed_date "when they were there"
        REAL lat
        REAL lon
    }
    web_facts {
        TEXT url PK
        TEXT rule_id PK
        TEXT label "loaded, scoured ..."
        TEXT quote "at most 200 characters"
        TEXT peak_id FK
    }
    label_candidates {
        INTEGER candidate_id PK
        TEXT submission_id FK
        TEXT proposed_wind_effect
        TEXT review_status "a person decides"
    }
    source_runs {
        INTEGER run_id PK
        TEXT source_id FK
        INTEGER rows_written
        TEXT status
        TEXT message
    }
```

An accepted candidate becomes a row in `observations`. The remaining tables (stations, satellite scenes, the
four-model comparison, search, pasted posts, the background service) are listed in
[docs/architecture.md](docs/architecture.md#tables).

## Folders

```text
src/mountain_software/
├── web/            FETCH + PARSE  condition and trip reports from websites
│   ├── polite.py       one request at a time, robots.txt, time limits
│   ├── crawl.py        the loop every website shares
│   ├── mcr.py          what is special about one website (explor8ion.py: another)
│   ├── page.py         small checked readers: dates, coordinates, text
│   ├── facts.py        wind facts from sentences, by phrase rules
│   └── store.py        STORE  reports and facts
├── weather/        FETCH + PARSE  Open-Meteo, four models at summit height, ECCC grid
├── avcan/          FETCH + PARSE  Avalanche Canada forecasts and MIN reports
├── satellite/      FETCH + PARSE  snow and bare ground from Sentinel-2
├── validation/     FETCH + PARSE  ridge-top stations, and how well the model matches them
├── terrain/        slope, aspect and wind shelter from the elevation model
├── exposure/       SCORE
│   ├── weather.py      which hours count, and the wind at a point's height
│   ├── methods.py      the formulas of B0 and M1, pure maths
│   ├── index.py        runs both for a route or a summit, stores the result
│   └── surface.py      the same formulas for every cell of a map
├── labels/         wind-effect labels proposed from reports, for a person to review
├── evaluation/     does M1 beat B0 on reviewed labels?
├── conditions/     plain-language summary of one peak, with evidence
├── observations/   field notes: checked file format and storage
├── extract/        wind facts read by a language model on this PC
├── catalogue/      the 11,000ers and their summit grids
├── viewer/         maps, the website, queries for the app
├── service/        keeps every source fresh in the background
├── health/         data coverage, run log, range checks
├── cli/            the `mountain` command, one module per group
├── schema.py       every table, as numbered steps
├── db.py           opens the database and brings it up to date
├── times.py        UTC in, UTC out
└── net.py          when to try a request again
app/                Streamlit pages
tests/              one file per module; fixtures/ holds small saved responses
data/               committed: routes, peaks, source list. Not committed: raw/, processed/, logs/
docs/               architecture, decisions, research log
tasks/              the ordered work list, one brief per task
```

## How to read this repo

Open these four files in this order. Together they follow one piece of evidence from a web page to a score.

1. [`web/mcr.py`](src/mountain_software/web/mcr.py): one website, from page to checked fields. The loop it
   plugs into is [`web/crawl.py`](src/mountain_software/web/crawl.py).
2. [`exposure/weather.py`](src/mountain_software/exposure/weather.py): which weather was known at a moment.
3. [`exposure/methods.py`](src/mountain_software/exposure/methods.py): the formulas, with no database in sight.
   Read it beside [`tests/test_exposure.py`](tests/test_exposure.py) and
   [`tests/test_exposure_edges.py`](tests/test_exposure_edges.py).
4. [`exposure/index.py`](src/mountain_software/exposure/index.py): `_score` joins steps 2 and 3, and
   `store_exposure` writes the rows.

Then browse [`schema.py`](src/mountain_software/schema.py) to see the database grow, and
[`docs/decisions.md`](docs/decisions.md) for why things are the way they are. A number such as D76 in a comment
points there.

## Set up, run, test

You need [uv](https://docs.astral.sh/uv/). The commands work in PowerShell and in other shells.

```powershell
uv sync --group app                  # install, including the app
uv run pytest -q                     # all tests, no network needed
uvx ruff@0.17.8 check                # lint, as in CI
uv run streamlit run app/Home.py     # the local app
```

The app works on an empty database and says what to load first. To fill it:

```powershell
uv run mountain routes load          # routes and summit grids
uv run mountain weather cells        # model grid cell of each point
uv run mountain weather backfill     # archive weather for the listed dates
uv run mountain terrain compute      # terrain features and wind shelter
uv run mountain exposure all         # score everything for now
uv run mountain daily                # or: every collector once, then score
```

To look at results:

```powershell
uv run mountain conditions brief --peak victoria_north --as-of 2026-11-09T18:00Z
uv run mountain topo export --peak athabasca     # 3D map of one peak, as one HTML file
uv run mountain site build                       # website of all peaks
uv run mountain status                           # coverage and freshness of the data
```

`uv run mountain --help` lists every command, and `-v` before a command shows what a collector is doing.
Keeping everything fresh in the background is described in [docs/always-on.md](docs/always-on.md).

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

## Project documents

- [`SPEC.md`](SPEC.md): v1 spec (what is being built and why)
- [`docs/status.md`](docs/status.md): v1 done checks, each with how it was checked
- [`docs/architecture.md`](docs/architecture.md): every package, table and convention in detail
- [`docs/decisions.md`](docs/decisions.md): every build decision and why
- [`tasks/backlog.md`](tasks/backlog.md): ordered work, one brief per task
- [`docs/roadmap.md`](docs/roadmap.md): phases and the upgrade timeline
- [`docs/weather-data.md`](docs/weather-data.md): what the weather APIs give, including issue-time limits
- [`docs/literature.md`](docs/literature.md): parameter sources
- [`docs/needs-from-mckinley.md`](docs/needs-from-mckinley.md): open questions
- [`CLAUDE.md`](CLAUDE.md) / [`AGENTS.md`](AGENTS.md): working rules for coding agents
- [`docs/mountain-software-overview.pdf`](docs/mountain-software-overview.pdf): overview, rebuilt with
  `uv sync --group docs` and `uv run python scripts/make_overview_pdf.py`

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
