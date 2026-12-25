# Idea: Avalanche Canada's public API as an input to the conditions platform

Status: idea for the long-term conditions platform (the per-peak website and
agent). Not built. Checked against the live API on 2026-12-03.

## Why

Avalanche Canada's public API delivers forecast products as JSON and forecast
areas as GeoJSON. Both are ready inputs for the platform's ingestion layer:
each peak can be matched to its official forecast area, and the platform can
show the current official forecast, with its issue time and link, next to
our own exploratory output.

## What the API returns (checked 2026-12-03)

| Endpoint | Format | Content |
|---|---|---|
| `https://api.avalanche.ca/forecasts/en/products` | JSON list | 24 current products (type `avalancheforecast`). Each `report` has `dateIssued`, `validUntil`, `timezone`, `title`, `highlights`, `confidence`, `summaries`, `dangerRatings`, `problems`, `terrainAndTravelAdvice`, `message` |
| `https://api.avalanche.ca/forecasts/en/areas` | GeoJSON FeatureCollection | 24 forecast areas as MultiPolygons, with `id` and `centroid` |
| `https://api.avalanche.ca/forecasts/en/metadata` | JSON list | product metadata (slug, type, title, ids) |

Related endpoints already used or tested in this project: the weather
station API (`weather.prod.avalanche.ca`, docs/stations.md) and the Mountain
Information Network (`api.avalanche.ca/min/submissions`, date range at most
31 days).

## Study areas mapped to forecast areas (point-in-polygon on route centres)

| Route | Forecast area (title on 2026-12-03) |
|---|---|
| Silverhorn (Columbia Icefield) | Brazeau-Churchill-Cirrus-Wilson-Fryatt-Icefields-Maligne-Marmot-Miette Lake-Pyramid |
| North Victoria (Lake Louise) | Banff-East Side 93N-Field-Kootenay-Lake Louise-Little Yoho-LLSA-Sunshine-West Side 93N |
| Sir Douglas West Ridge, French-Haig-Robertson (Burstall) | Bow Valley-Highwood Pass-North 40-Spray - KLakes |

Area polygons and titles can change between seasons, so the match must be
recomputed from the GeoJSON, not hard-coded.

## How it would fit

- Ingestion: fetch products and areas on the same schedule as the weather
  collector; store raw responses in git-ignored `data/raw/avcan/`; keep the
  forecast's `dateIssued` and `validUntil` as separate UTC fields (the same
  issue-time / valid-time rule as Module 2).
- Each peak gets its forecast area by point-in-polygon on the GeoJSON.
- Display: link to and quote the official forecast's own headline, issue time
  and validity, clearly labelled as Avalanche Canada's forecast, next to our
  "relative exposure to potential wind loading". Our output is never merged
  into, or shown as, the official forecast.
- Research use: the `problems` field (for example wind slab, with aspects and
  elevations) is a dated, independent description of where loading was
  expected. It is a forecast, not an observation, so it is context, not a
  field label.

## Constraints

- Terms: Avalanche Canada's terms of use say material may not be reproduced
  without prior written consent. Reading the API for research and linking to
  forecasts is fine; republishing forecast text or danger ratings on a public
  site needs their permission first. Ask before the platform goes public.
- Wording rules still apply: no verdicts on whether terrain may be entered, and no colour scale that
  imitates the danger scale for our own output. If official danger ratings
  are shown, show them as Avalanche Canada's, with their link.
- Raw forecast data is not committed to the public repository.

## Field names seen on the live API (2026-12-18, used by `src/mountain_software/avcan/`)

Status changed: built in tasks P2-01 (forecasts, areas) and P2-02 (MIN).

**Forecasts.** `/forecasts/en/products` is a list of products: `id` (report id + `_` + area
id), `url` (public forecast page), `type` (`avalancheforecast`), `area.id`, `owner.display`,
and `report` with `dateIssued`, `validUntil` (ISO times, with or without milliseconds, `Z`),
`timezone`, `title`, plus the forecast text and ratings we do not store. `/forecasts/en/areas`
is a FeatureCollection whose features have `id` (the same hash as `area.id`), `bbox`,
`properties.centroid` and a MultiPolygon; it has no titles. `/forecasts/en/metadata` gives
`area.name` per `area.id`. 23 products and 23 areas on 2026-12-18.

**MIN, current endpoint (since 2026-12-24, D89).** `/min/submissions?fromdate=YYYY-MM-DD&todate=YYYY-MM-DD`,
at most 31 days, no paging: `{items: [...]}` with every field of every report. Reports to October 2026
are data schema 1 (the fields described below). Since 2026-10-22, schema 3: `date` (day only),
`submissionDatetime`, `updatedDatetime`, `instability` (`windLoading`, `whumpfing`, `shootingCracks`,
`newSnow`, `none`), `sawAvalanche`, `avalanches` (each with `problem`, `aspect`, `elevation`, `size`), `comments`.

**MIN, old endpoint (almost nothing since 2026-10-22).** `/min/en/submissions?fromdate=YYYY-MM-DD&todate=YYYY-MM-DD&pagesize=N&page=P`.
`fromdate` is required; a range over 31 days returns HTTP 400 ("the date range can't exceed
31 days"); `pagesize` (lower case) works up to at least 200, `page` starts at 1. The answer
is `{itemCount, page, pageSize, totalPages, items: {data: [...]}}`. A list item has `id`,
`title`, `datetime` (observation time), `username`, `userID`, `location.latitude/longitude`,
`region`, `observations` (counts per type: quick, weather, snowpack, avalanche, incident),
`imageCount`, `tags`. `/min/en/submissions/{id}` adds `submissionDatetime` (publication
time), `images` (photo links) and the observation fields. Wind-related fields stored:
`quick.weather` (`windy`), `quick.snowConditions` (`windAffected`),
`quick.climbingWindConditions`, `weather.windSpeed`, `weather.windDirection`,
`weather.blowingSnow`, `avalanche.windExposure` (`leeSlope`, `crossLoadedSlope`, ...),
`avalanche.startZoneAspect`, `snowpack.siteAspect`, `snowpack.surfaceConditions`. The public
page of a report is `https://avalanche.ca/mountain-information-network/submissions/{id}`
(the route exists on the site; its content is rendered in the browser).
