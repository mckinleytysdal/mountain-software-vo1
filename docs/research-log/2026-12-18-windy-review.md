# Windy.com review: what to learn from it (2026-12-18)

Question: which parts of Windy.com would help this project, and how can we build them
ourselves from open data?

Method: Windy's public pages, app listing, community forum and terms; documentation of the
open data and open-source map libraries named below. No Windy code, tiles or API responses
were copied or inspected. Forum posts are user reports, not Windy documentation.

## Not done, on purpose

Windy's terms have a "Prohibited activities" section (4.6), and a Windy staff member wrote
that using the Windy API or embed in any weather application is against their terms. So this
project does not decompile Windy, scrape its tiles or forecasts, or embed its map. It can link
to windy.com for a peak's coordinates. The useful part of Windy is its design and its data
sources, and most of its sources are open: ECMWF open data (CC BY 4.0), GFS (public domain),
and HRDPS and GEM from Environment Canada (Open Government Licence), all also available
through Open-Meteo (CC BY 4.0), which this project already uses.

## What Windy does well, and what we would build

| Windy feature | Why it helps here | Our version | Effort |
|---|---|---|---|
| Model comparison (ECMWF, GFS, ICON and others side by side) | Model disagreement is honest uncertainty, which our wording rules ask for | Fetch HRDPS, GEM global and ECMWF IFS for each peak cell through Open-Meteo; show their spread in wind and snowfall, and say when they disagree | M |
| Wind at altitude (pressure-level selector) | 11,000 ft is 3,353 m, about 670 hPa, between the 700 and 600 hPa levels | Add 600 hPa wind and temperature; interpolate to summit height instead of using 700 hPa alone | S |
| Animated wind particles on the map | Shows at a glance where wind comes from and how strong it is across a range | Particle layer from an open library (leaflet-velocity-ts, MIT; or maplibre-gl-wind on deck.gl) fed with the HRDPS u/v wind grid; visual context only, never a rating | M |
| Time slider through forecast hours | People want "what about tomorrow at 06:00" | Slider on the Peak page over the stored run's forecast hours, with data age shown for each hour | S |
| Meteogram / airgram for a point | Wind, snow, temperature and freezing level in one view | Extend the 72 h chart to 48 h ahead, and draw freezing level in metres against the summit height. Windy's airgram uses a pressure axis, which forum users find hard to read | S |
| Sounding (skew-T) | Shows inversions: cold valley, warm ridge | A simple temperature profile by height at the peak cell, with the summit marked; not a full skew-T | M |
| Point forecast on click | Any spot, not only stored points | Click a summit-grid or route point to see its own cell's forecast | S |

## Where Windy is weak for mountains, and where we can do better

- Model ground sits far below summits. A forum post notes ECMWF puts Mount Logan at 3,028 m
  instead of 5,858 m. Windy does not make this obvious; we already show model ground height
  against summit height and adjust temperature by height. Keep that visible on every chart.
- Snow depth from a 9 km model is poor in steep terrain (Windy forum). We should not show model
  snow depth as fact; show model snowfall as an estimate, and measured snow from stations where
  open data allows it (BC automated snow weather stations and Alberta snow pillows are
  candidates to check, not yet verified).
- Freezing level is shown in pressure units in the airgram. Show it in metres next to the
  summit and route heights.

## Order to build (proposed, for McKinley to move into the backlog)

1. 600 hPa wind and summit-height interpolation (feeds M1 directly, smallest change).
2. 48 h forecast meteogram with freezing level against summit height.
3. Time slider on the Peak page.
4. Model comparison and spread as uncertainty.
5. Animated wind particles on the map.
6. Temperature profile (sounding-style).

Each item needs a decision record and tests; the particle layer needs a decision on the
library and on serving the wind grid to the browser.

## Sources

- [Windy forum: Windy's forecast for mountain hiking](https://community.windy.com/topic/22504/how-to-use-windy-s-forecast-for-mountain-hiking/7)
- [Windy forum: forecasts at high elevation](https://community.windy.com/topic/16438/forecasts-at-high-elevation-in-mountains-seem-inconsistent)
- [Windy forum: sounding forecast](https://community.windy.com/topic/6998/windy-offers-sounding-forecast)
- [Windy forum: snow level](https://community.windy.com/topic/24680/snow-level-wrong)
- [Windy forum: same model, different apps](https://community.windy.com/topic/31111/why-same-model-ecmwf-differ-in-other-sites-apps)
- [Windy forum: reusing data from plugins and the terms](https://community.windy.com/topic/36116/please-clarify-downloading-reusing-data-from-plugins-and-windy-terms-conditions)
- [Windy forum: API pricing for small projects](https://community.windy.com/topic/19567/windy-api-pricing-model-for-small-projects)
- [Windy app listing](https://apps.apple.com/ro/app/windy-com/id1161387262)
- [ECMWF open data](https://ecmwf.int/en/forecasts/datasets/open-data)
- [Open-Meteo ECMWF API](https://open-meteo.com/en/docs/ecmwf-api) and [ensemble API](https://open-meteo.com/en/docs/ensemble-api)
- [leaflet-velocity-ts](https://www.npmjs.com/package/leaflet-velocity-ts), [maplibre-gl-wind](https://jsr.io/@geoql/maplibre-gl-wind), [windgl](https://github.com/openearth/windgl)
