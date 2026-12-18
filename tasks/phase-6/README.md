# Phase 6: the mountain network (planned 2026-12-18, D76)

Always-on collection on McKinley's PC that keeps a conditions database and map of the
11,000ers and the terrain between them current. Briefs are written one at a time, before each
task starts. Decisions from the planning interview are in D76.

| ID | Task | Notes |
|---|---|---|
| P6-01 | Crawler framework | robots.txt, at most 1 request per 5 s per site, identifies itself, page cache, source registry entry per site, schedule: weather every 6 h, Avalanche Canada hourly in season, web daily and every few hours when a storm is forecast over the peaks |
| P6-02 | Open-web report sources | only sites whose terms and robots.txt allow it; store link, date, author and extracted facts, never copies |
| P6-03 | Fact extraction | P3-02 rules first, then the local model (LM Studio) for what rules miss; every fact tied to a quoted sentence; precision measured on a hand-checked sample per method |
| P6-04 | Search | SQLite FTS5 and sqlite-vec embeddings from a local model, so reports can be searched by meaning |
| P6-05 | Manual capture | paste text, a screenshot or a link (and a one-click browser capture) for posts McKinley reads on social media; read by the local model; private, kept on this PC |
| P6-06 | Time decay hypotheses | decay is a pluggable function; compare models (fixed half-life, weather-driven, Bayesian with forgetting) against labels once enough exist |
| P6-07 | Windy-inspired views | from `docs/research-log/2026-12-18-windy-review.md`: 600 hPa wind and summit-height interpolation, 48 h meteogram with freezing level, time slider, model spread, wind particles, temperature profile |

Not built: agents that log into McKinley's Facebook or Instagram, or scrapers for sites whose
terms forbid it (AllTrails, Mountain Project, Strava, Windy).
