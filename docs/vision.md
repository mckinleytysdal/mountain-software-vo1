# Long-term vision

Context only. v1 scope is in `SPEC.md`; the upgrade path is in `docs/roadmap.md`.
Written from McKinley's overview of 2026-12-14.

**Canadian Rockies Mountain Software:** an alpine conditions intelligence and predictive
modelling platform in Python, starting with the 58 peaks over 11,000 ft.

- **Pipelines:** weather (historical and forecast), stations and snowpack (depth, SWE),
  remote sensing, DEMs, climbing reports. Every record keeps timestamp, coordinates,
  elevation, source and quality flags, and the pipelines handle missing, irregular and
  unreliable data.
- **Terrain-aware weather:** slope, aspect, curvature and exposure features; elevation
  corrections, interpolation, kriging and regression-kriging, calibration, physics-informed
  ML. Question: can this beat the regional forecast and weather-only baselines?
- **Report extraction:** LLM/NLP extraction of climbing reports into structured
  observations with source, evidence text and confidence; observation kept apart from
  speculation; evaluated on labelled examples with precision and recall.
- **Route intelligence:** condition timelines, forecast against past observations,
  freshness, source reliability; observed, forecast, model-inferred and official warning
  kept visibly separate. Decision support only, never an authoritative avalanche forecast.
- **Research:** weather calibration, snow and route conditions, spatio-temporal models,
  Bayesian updating, observation relevance weighting. Simple models first; chronological and
  geographic holdouts; calibration and uncertainty.
- **Stack:** SQLite, Pydantic, Pandas/NumPy/Xarray, Rasterio/GeoPandas, SciPy/scikit-learn.
  Raw and processed data separate; reproducible. No multi-agent system, vector database or
  distributed setup early.
- **3D terrain viewers** showing verified recorded GPX tracks (for example AA Col,
  Silverhorn, Athabasca North Face), once topographic and route data allow.
- Separate from the 11,000ers website (they may share geo and visual code later).
- Also a portfolio project: statistics, software engineering, geospatial, ML.
- Key blocker throughout: ground-truth observations.
