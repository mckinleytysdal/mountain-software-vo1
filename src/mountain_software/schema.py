"""The database schema, as a numbered list of steps ("migrations"). ``db.py`` applies them.

Read it from top to bottom to see the schema grow; the README has a diagram of the result.

Rules: a schema change is a new step at the end. Never edit an old one, because databases that already
ran it would not get the change. Each step runs in one transaction and has a test.
"""

from __future__ import annotations

MIGRATIONS: list[str] = [
    # 1: Module 1, route points
    """
    CREATE TABLE regions (
        region_id   TEXT PRIMARY KEY,
        name        TEXT NOT NULL,
        notes       TEXT
    );

    CREATE TABLE peaks (
        peak_id            TEXT PRIMARY KEY,
        name               TEXT NOT NULL,
        region_id          TEXT NOT NULL REFERENCES regions(region_id),
        published_elev_m   REAL,
        elev_source        TEXT,
        is_11000er         INTEGER NOT NULL DEFAULT 0 CHECK (is_11000er IN (0, 1)),
        notes              TEXT
    );

    CREATE TABLE routes (
        route_id            TEXT PRIMARY KEY,
        name                TEXT NOT NULL,
        region_id           TEXT NOT NULL REFERENCES regions(region_id),
        peak_id             TEXT REFERENCES peaks(peak_id),
        route_shape         TEXT NOT NULL CHECK (route_shape IN ('one_way', 'out_and_back', 'loop')),
        track_date_utc      TEXT,
        is_timed            INTEGER NOT NULL CHECK (is_timed IN (0, 1)),
        n_points_raw        INTEGER NOT NULL,
        n_points_clean      INTEGER NOT NULL,
        n_points_used       INTEGER NOT NULL,
        distance_raw_m      REAL NOT NULL,
        distance_m          REAL NOT NULL,
        gain_gpx_m          REAL,
        min_ele_gpx_m       REAL,
        max_ele_gpx_m       REAL,
        gain_threshold_m    REAL NOT NULL,
        thin_interval_s     REAL,
        method_version      TEXT NOT NULL,
        loaded_at_utc       TEXT NOT NULL,
        notes               TEXT
    );

    CREATE TABLE route_sources (
        route_id                TEXT PRIMARY KEY REFERENCES routes(route_id) ON DELETE CASCADE,
        source                  TEXT NOT NULL,
        source_url              TEXT,
        file_name               TEXT NOT NULL,
        file_sha256             TEXT NOT NULL,
        download_date           TEXT NOT NULL,
        terms_note              TEXT NOT NULL,
        gpx_creator             TEXT,
        gpx_copyright_author    TEXT,
        gpx_licence             TEXT,
        redistribution_allowed  INTEGER NOT NULL CHECK (redistribution_allowed IN (0, 1)),
        committed_to_repo       INTEGER NOT NULL CHECK (committed_to_repo IN (0, 1))
    );

    CREATE TABLE route_points (
        route_id           TEXT NOT NULL REFERENCES routes(route_id) ON DELETE CASCADE,
        seq                INTEGER NOT NULL,
        distance_along_m   REAL NOT NULL,
        lat                REAL NOT NULL,
        lon                REAL NOT NULL,
        ele_gpx_m          REAL,
        time_utc           TEXT,
        method_version     TEXT NOT NULL,
        PRIMARY KEY (route_id, seq)
    );
    """,
    # 2: Module 2, weather cells and forecasts
    """
    -- One row per model grid cell. The cell is named by the grid coordinates
    -- the API returns, never by the coordinates we asked for.
    CREATE TABLE weather_cells (
        cell_id          INTEGER PRIMARY KEY,
        model            TEXT NOT NULL,
        grid_lat         REAL NOT NULL,
        grid_lon         REAL NOT NULL,
        model_elev_m     REAL,
        first_seen_utc   TEXT NOT NULL,
        UNIQUE (model, grid_lat, grid_lon)
    );

    -- Which cell each route point falls in.
    CREATE TABLE route_point_cells (
        route_id             TEXT NOT NULL,
        seq                  INTEGER NOT NULL,
        model                TEXT NOT NULL,
        cell_id              INTEGER NOT NULL REFERENCES weather_cells(cell_id),
        distance_to_cell_m   REAL NOT NULL,
        ele_offset_gpx_m     REAL,
        method_version       TEXT NOT NULL,
        PRIMARY KEY (route_id, seq, model),
        FOREIGN KEY (route_id, seq) REFERENCES route_points(route_id, seq) ON DELETE CASCADE
    );

    -- One row per HTTP request to a weather API, pointing at the raw file.
    CREATE TABLE weather_fetches (
        fetch_id          INTEGER PRIMARY KEY,
        endpoint          TEXT NOT NULL,
        product           TEXT NOT NULL,
        model             TEXT NOT NULL,
        params_json       TEXT NOT NULL,
        raw_path          TEXT NOT NULL,
        raw_sha256        TEXT NOT NULL,
        fetched_at_utc    TEXT NOT NULL,
        issue_time_utc    TEXT,
        issue_time_note   TEXT NOT NULL,
        units_json        TEXT,
        missing_json      TEXT,
        n_locations       INTEGER NOT NULL
    );

    -- Hourly model values per cell.
    --   product 'single_run'           one model run; issue_time_utc is the true run (initialisation) time
    --   product 'historical_stitched'  first hours of successive runs glued together; issue time unknown
    CREATE TABLE forecast_snapshots (
        snapshot_id              INTEGER PRIMARY KEY,
        cell_id                  INTEGER NOT NULL REFERENCES weather_cells(cell_id),
        model                    TEXT NOT NULL,
        product                  TEXT NOT NULL CHECK (product IN ('single_run', 'historical_stitched')),
        issue_time_utc           TEXT,
        issue_time_known         INTEGER NOT NULL CHECK (issue_time_known IN (0, 1)),
        issue_key                TEXT GENERATED ALWAYS AS (COALESCE(issue_time_utc, 'unknown')) VIRTUAL,
        valid_time_utc           TEXT NOT NULL,
        lead_hours               REAL,
        temperature_2m_c         REAL,
        wind_speed_10m_kmh       REAL,
        wind_direction_10m_deg   REAL,
        wind_gusts_10m_kmh       REAL,
        snowfall_cm              REAL,
        precipitation_mm         REAL,
        fetch_id                 INTEGER NOT NULL REFERENCES weather_fetches(fetch_id),
        method_version           TEXT NOT NULL,
        CHECK ((product = 'single_run' AND issue_time_utc IS NOT NULL AND issue_time_known = 1 AND lead_hours IS NOT NULL)
            OR (product = 'historical_stitched' AND issue_time_utc IS NULL AND issue_time_known = 0 AND lead_hours IS NULL))
    );
    CREATE UNIQUE INDEX forecast_snapshots_one_value
        ON forecast_snapshots (cell_id, model, product, issue_key, valid_time_utc);
    CREATE INDEX forecast_snapshots_valid ON forecast_snapshots (valid_time_utc);
    """,
    # 3: Module 3, DEM terrain features
    """
    CREATE TABLE dem_sources (
        dem_id                 INTEGER PRIMARY KEY,
        name                   TEXT NOT NULL,
        url                    TEXT NOT NULL,
        licence                TEXT NOT NULL,
        crs                    TEXT NOT NULL,
        res_m                  REAL NOT NULL,
        path                   TEXT NOT NULL,
        sha256                 TEXT NOT NULL UNIQUE,
        fetched_at_utc         TEXT,
        request_bounds_wgs84   TEXT
    );

    -- Terrain at each route point. Elevation here is DEM elevation, the one
    -- to use for terrain work (GPX elevation stays in route_points).
    CREATE TABLE terrain_features (
        route_id            TEXT NOT NULL,
        seq                 INTEGER NOT NULL,
        dem_id              INTEGER NOT NULL REFERENCES dem_sources(dem_id),
        dem_elev_m          REAL,
        slope_deg           REAL,
        aspect_true_deg     REAL,
        convergence_deg     REAL NOT NULL,
        curvature_per_m     REAL,
        tpi_small_m         REAL,
        tpi_large_m         REAL,
        tpi_small_std       REAL,
        tpi_large_std       REAL,
        slope_position      TEXT,
        landform_class      TEXT,
        surface_class       TEXT NOT NULL DEFAULT 'unknown',
        params_json         TEXT NOT NULL,
        method_version      TEXT NOT NULL,
        PRIMARY KEY (route_id, seq, dem_id),
        FOREIGN KEY (route_id, seq) REFERENCES route_points(route_id, seq) ON DELETE CASCADE
    );

    -- Maximum upwind slope (Sx) for each route point and wind direction.
    CREATE TABLE route_point_sx (
        route_id             TEXT NOT NULL,
        seq                  INTEGER NOT NULL,
        dem_id               INTEGER NOT NULL REFERENCES dem_sources(dem_id),
        dmax_m               REAL NOT NULL,
        wind_from_true_deg   REAL NOT NULL,
        sx_deg               REAL,
        method_version       TEXT NOT NULL,
        PRIMARY KEY (route_id, seq, dem_id, dmax_m, wind_from_true_deg),
        FOREIGN KEY (route_id, seq) REFERENCES route_points(route_id, seq) ON DELETE CASCADE
    );
    """,
    # 4: Module 4, relative exposure to potential wind loading
    """
    CREATE TABLE exposure_scores (
        route_id            TEXT NOT NULL,
        seq                 INTEGER NOT NULL,
        method              TEXT NOT NULL CHECK (method IN ('B0', 'M1')),
        method_version      TEXT NOT NULL,
        as_of_utc           TEXT NOT NULL,
        window_start_utc    TEXT NOT NULL,
        window_end_utc      TEXT NOT NULL,
        data_age_hours      REAL,
        inputs_json         TEXT NOT NULL,
        raw_score           REAL,
        relative_index      REAL CHECK (relative_index IS NULL OR (relative_index >= 0 AND relative_index <= 1)),
        detail_json         TEXT,
        created_at_utc      TEXT NOT NULL,
        PRIMARY KEY (route_id, seq, method, method_version, as_of_utc),
        FOREIGN KEY (route_id, seq) REFERENCES route_points(route_id, seq) ON DELETE CASCADE
    );
    """,
    # 5: 700 hPa (about ridge-top height) wind, height and temperature
    """
    ALTER TABLE forecast_snapshots ADD COLUMN wind_speed_700hpa_kmh REAL;
    ALTER TABLE forecast_snapshots ADD COLUMN wind_direction_700hpa_deg REAL;
    ALTER TABLE forecast_snapshots ADD COLUMN geopotential_height_700hpa_m REAL;
    ALTER TABLE forecast_snapshots ADD COLUMN temperature_700hpa_c REAL;
    ALTER TABLE weather_fetches ADD COLUMN variables TEXT;
    """,
    # 6: Module 5, observations
    """
    CREATE TABLE observations (
        obs_key               TEXT PRIMARY KEY,
        source_type           TEXT NOT NULL,
        observer              TEXT NOT NULL,
        observed_at_utc       TEXT NOT NULL,
        time_precision        TEXT NOT NULL,
        published_at_utc      TEXT,
        confidence            TEXT NOT NULL CHECK (confidence IN ('high', 'medium', 'low')),
        needs_review          INTEGER NOT NULL CHECK (needs_review IN (0, 1)),
        peak_id               TEXT,
        route_id              TEXT,
        lat                   REAL,
        lon                   REAL,
        elev_m                REAL,
        location_note         TEXT,
        landform              TEXT NOT NULL,
        aspect_deg            REAL,
        nearest_route_id      TEXT,
        nearest_seq           INTEGER,
        nearest_distance_m    REAL,
        wind_effect           TEXT NOT NULL,
        is_negative           INTEGER NOT NULL CHECK (is_negative IN (0, 1)),
        fields_json           TEXT NOT NULL,
        sentence              TEXT NOT NULL,
        loaded_at_utc         TEXT NOT NULL
    );

    CREATE TABLE observation_evidence (
        evidence_id    INTEGER PRIMARY KEY,
        obs_key        TEXT NOT NULL REFERENCES observations(obs_key) ON DELETE CASCADE,
        kind           TEXT NOT NULL CHECK (kind IN ('quote', 'link', 'photo')),
        text           TEXT,
        url            TEXT,
        author         TEXT,
        published      TEXT,
        note           TEXT
    );
    """,
    # 7: a route's date is the local (Rockies) calendar date, not the UTC one
    """
    ALTER TABLE routes RENAME COLUMN track_date_utc TO track_date_local;
    """,
    # 8: weather stations for checking the model (raw data stays out of git)
    """
    CREATE TABLE stations (
        station_id     INTEGER PRIMARY KEY,
        network        TEXT NOT NULL,
        name           TEXT NOT NULL,
        lat            REAL NOT NULL,
        lon            REAL NOT NULL,
        elev_m         REAL,
        source         TEXT,
        external_id    TEXT
    );
    CREATE TABLE station_obs (
        station_id       INTEGER NOT NULL REFERENCES stations(station_id),
        valid_time_utc   TEXT NOT NULL,
        air_temp_c       REAL,
        wind_speed_kmh   REAL,
        wind_from_deg    REAL,
        wind_gust_kmh    REAL,
        rel_humidity     REAL,
        snow_height_cm   REAL,
        PRIMARY KEY (station_id, valid_time_utc)
    );
    CREATE TABLE station_cells (
        station_id   INTEGER NOT NULL REFERENCES stations(station_id),
        model        TEXT NOT NULL,
        cell_id      INTEGER NOT NULL REFERENCES weather_cells(cell_id),
        PRIMARY KEY (station_id, model)
    );
    """,
    # 9: P1-02, summit-point peaks: a sample grid around a summit stands in for a route
    """
    ALTER TABLE peaks ADD COLUMN summit_lat REAL;
    ALTER TABLE peaks ADD COLUMN summit_lon REAL;
    ALTER TABLE peaks ADD COLUMN sample_radius_m REAL;
    ALTER TABLE peaks ADD COLUMN summit_source TEXT;

    -- Ring 0 is the summit; ring k lies k * spacing metres out on each bearing.
    CREATE TABLE peak_points (
        peak_id          TEXT NOT NULL REFERENCES peaks(peak_id) ON DELETE CASCADE,
        point_id         INTEGER NOT NULL,
        ring             INTEGER NOT NULL CHECK (ring >= 0),
        ring_m           REAL NOT NULL,
        bearing_deg      REAL,
        lat              REAL NOT NULL,
        lon              REAL NOT NULL,
        method_version   TEXT NOT NULL,
        PRIMARY KEY (peak_id, point_id)
    );

    -- Which weather cell each peak point falls in (same meaning as route_point_cells).
    CREATE TABLE peak_point_cells (
        peak_id              TEXT NOT NULL,
        point_id             INTEGER NOT NULL,
        model                TEXT NOT NULL,
        cell_id              INTEGER NOT NULL REFERENCES weather_cells(cell_id),
        distance_to_cell_m   REAL NOT NULL,
        method_version       TEXT NOT NULL,
        PRIMARY KEY (peak_id, point_id, model),
        FOREIGN KEY (peak_id, point_id) REFERENCES peak_points(peak_id, point_id) ON DELETE CASCADE
    );

    -- Terrain at each peak point (same columns and meaning as terrain_features).
    CREATE TABLE peak_terrain_features (
        peak_id             TEXT NOT NULL,
        point_id            INTEGER NOT NULL,
        dem_id              INTEGER NOT NULL REFERENCES dem_sources(dem_id),
        dem_elev_m          REAL,
        slope_deg           REAL,
        aspect_true_deg     REAL,
        convergence_deg     REAL NOT NULL,
        curvature_per_m     REAL,
        tpi_small_m         REAL,
        tpi_large_m         REAL,
        tpi_small_std       REAL,
        tpi_large_std       REAL,
        slope_position      TEXT,
        landform_class      TEXT,
        surface_class       TEXT NOT NULL DEFAULT 'unknown',
        params_json         TEXT NOT NULL,
        method_version      TEXT NOT NULL,
        PRIMARY KEY (peak_id, point_id, dem_id),
        FOREIGN KEY (peak_id, point_id) REFERENCES peak_points(peak_id, point_id) ON DELETE CASCADE
    );
    """,
    # 10: P1-03, source registry, run log and quality flags
    """
    -- Every data source, with its licence and terms. Reference data: change it
    -- with a new migration, never by editing this one.
    CREATE TABLE data_sources (
        source_id    TEXT PRIMARY KEY,
        name         TEXT NOT NULL,
        url          TEXT NOT NULL,
        licence      TEXT NOT NULL CHECK (length(trim(licence)) > 0),
        terms_note   TEXT NOT NULL CHECK (length(trim(terms_note)) > 0)
    );
    INSERT INTO data_sources (source_id, name, url, licence, terms_note) VALUES
    ('open_meteo_hrdps', 'Open-Meteo, GEM HRDPS Continental (single runs and historical forecast)',
     'https://open-meteo.com/',
     'CC BY 4.0 (Open-Meteo); model data from Environment and Climate Change Canada, Open Government Licence - Canada',
     'Attribute "Weather data by Open-Meteo.com". The free API tier is for non-commercial use only. Raw responses stay in git-ignored data/raw/.'),
    ('nrcan_mrdem30', 'NRCan MRDEM-30 digital terrain model',
     'https://canelevation-dem.s3.ca-central-1.amazonaws.com/mrdem-30/mrdem-30-dtm.tif',
     'Open Government Licence - Canada 2.0; contains modified Copernicus GLO-30 data',
     'Attribution must credit NRCan and Copernicus GLO-30. DEM windows are cached in git-ignored data/raw/dem/.'),
    ('avcan_stations', 'Avalanche Canada weather stations (measurements API)',
     'https://weather.prod.avalanche.ca/',
     'Avalanche Canada terms of use: no reproduction without prior written consent',
     'Hourly station values are never committed or republished; only summary statistics are published (docs/stations.md).'),
    ('avcan_forecasts', 'Avalanche Canada avalanche forecasts and forecast areas',
     'https://api.avalanche.ca/',
     'Avalanche Canada terms of use: no reproduction without prior written consent',
     'Raw forecasts are never committed. Shown only as Avalanche Canada''s, with issue time and a link; never merged into our output. Ask before any public site shows forecast text or ratings.'),
    ('avcan_min', 'Avalanche Canada Mountain Information Network (MIN) reports',
     'https://www.avalanche.ca/mountain-information-network',
     'Avalanche Canada terms of use; reports are written by the public',
     'Store link, date, author and extracted facts only; at most a short evidence quote; no copies of text or photos. Test fixtures are trimmed and scrubbed of names and photos.'),
    ('own_observations', 'McKinley''s own field observations',
     'https://github.com/mckinleytysdal/mountain-software-vo1',
     'McKinley''s own data, released with this repository',
     'Own observation files stay local unless McKinley decides to commit them (P3-01).');

    -- One row per collector run, including runs that failed.
    CREATE TABLE source_runs (
        run_id          INTEGER PRIMARY KEY,
        source_id       TEXT NOT NULL REFERENCES data_sources(source_id),
        started_utc     TEXT NOT NULL,
        finished_utc    TEXT NOT NULL,
        rows_written    INTEGER NOT NULL DEFAULT 0,
        status          TEXT NOT NULL CHECK (status IN ('ok', 'partial', 'failed')),
        message         TEXT
    );
    CREATE INDEX source_runs_latest ON source_runs (source_id, finished_utc);

    -- Values outside physical ranges are kept and flagged, never dropped.
    ALTER TABLE forecast_snapshots ADD COLUMN quality_flag TEXT;
    """,
    # 11: P2-01, Avalanche Canada forecast areas and forecasts (links and times only)
    """
    CREATE TABLE avcan_areas (
        area_id         TEXT PRIMARY KEY,
        title           TEXT,
        centroid_lat    REAL,
        centroid_lon    REAL,
        bbox_json       TEXT,
        geometry_json   TEXT NOT NULL,
        raw_path        TEXT NOT NULL,
        fetched_utc     TEXT NOT NULL
    );

    -- One row per official forecast. Issue and valid times are separate UTC
    -- fields. Forecast text and danger ratings stay in the raw file only.
    CREATE TABLE avcan_forecasts (
        forecast_id       INTEGER PRIMARY KEY,
        area_id           TEXT NOT NULL,
        date_issued_utc   TEXT NOT NULL,
        valid_until_utc   TEXT NOT NULL,
        product_id        TEXT NOT NULL,
        timezone          TEXT,
        title             TEXT NOT NULL,
        url               TEXT NOT NULL,
        owner             TEXT,
        raw_path          TEXT NOT NULL,
        fetched_utc       TEXT NOT NULL,
        method_version    TEXT NOT NULL,
        UNIQUE (area_id, date_issued_utc),
        CHECK (valid_until_utc > date_issued_utc)
    );

    CREATE TABLE peak_forecast_areas (
        peak_id          TEXT PRIMARY KEY REFERENCES peaks(peak_id) ON DELETE CASCADE,
        area_id          TEXT NOT NULL REFERENCES avcan_areas(area_id),
        points_inside    INTEGER NOT NULL,
        points_total     INTEGER NOT NULL,
        summit_inside    INTEGER NOT NULL CHECK (summit_inside IN (0, 1)),
        method_version   TEXT NOT NULL,
        mapped_utc       TEXT NOT NULL
    );
    """,
    # 12: P2-02, Mountain Information Network reports near our regions
    """
    -- Public field reports. Observed time (when the person was out) and
    -- published time (when they submitted it) are separate UTC fields. No free
    -- text and no photo links: those stay in the raw file (data/raw/min/).
    CREATE TABLE min_submissions (
        submission_id    TEXT PRIMARY KEY,
        observed_utc     TEXT NOT NULL,
        published_utc    TEXT,
        lat              REAL NOT NULL,
        lon              REAL NOT NULL,
        region_id        TEXT NOT NULL REFERENCES regions(region_id),
        title            TEXT NOT NULL,
        url              TEXT NOT NULL,
        author           TEXT,
        obs_types        TEXT NOT NULL,
        wind_json        TEXT NOT NULL,
        image_count      INTEGER NOT NULL DEFAULT 0,
        raw_path         TEXT NOT NULL,
        fetched_utc      TEXT NOT NULL,
        method_version   TEXT NOT NULL
    );
    CREATE INDEX min_submissions_region_time ON min_submissions (region_id, observed_utc);
    """,
    # 13: P3-02, wind-effect label candidates proposed by rules, reviewed by a person
    """
    CREATE TABLE label_candidates (
        candidate_id          INTEGER PRIMARY KEY,
        submission_id         TEXT NOT NULL REFERENCES min_submissions(submission_id) ON DELETE CASCADE,
        rule_id               TEXT NOT NULL,
        rule_version          TEXT NOT NULL,
        proposed_wind_effect  TEXT NOT NULL,
        evidence_quote        TEXT NOT NULL CHECK (length(evidence_quote) <= 200),
        match_kind            TEXT NOT NULL CHECK (match_kind IN ('route', 'peak', 'region')),
        match_id              TEXT,
        match_point           INTEGER,
        distance_m            REAL,
        peak_id               TEXT,
        review_status         TEXT NOT NULL DEFAULT 'todo' CHECK (review_status IN ('todo', 'accepted', 'rejected')),
        final_wind_effect     TEXT,
        note                  TEXT,
        reviewed_utc          TEXT,
        proposed_utc          TEXT NOT NULL,
        obs_key               TEXT,
        UNIQUE (submission_id, rule_id)
    );
    CREATE INDEX label_candidates_status ON label_candidates (review_status);
    """,
    # 14: P5-04, summit grids scored like routes: wind shelter (Sx) and B0/M1 results per peak point
    """
    CREATE TABLE peak_point_sx (
        peak_id              TEXT NOT NULL,
        point_id             INTEGER NOT NULL,
        dem_id               INTEGER NOT NULL REFERENCES dem_sources(dem_id),
        dmax_m               REAL NOT NULL,
        wind_from_true_deg   REAL NOT NULL,
        sx_deg               REAL,
        method_version       TEXT NOT NULL,
        PRIMARY KEY (peak_id, point_id, dem_id, dmax_m, wind_from_true_deg),
        FOREIGN KEY (peak_id, point_id) REFERENCES peak_points(peak_id, point_id) ON DELETE CASCADE
    );

    -- Same columns and meaning as exposure_scores; the rank is within one summit grid and window.
    CREATE TABLE peak_exposure_scores (
        peak_id             TEXT NOT NULL,
        point_id            INTEGER NOT NULL,
        method              TEXT NOT NULL CHECK (method IN ('B0', 'M1')),
        method_version      TEXT NOT NULL,
        as_of_utc           TEXT NOT NULL,
        window_start_utc    TEXT NOT NULL,
        window_end_utc      TEXT NOT NULL,
        data_age_hours      REAL,
        inputs_json         TEXT NOT NULL,
        raw_score           REAL,
        relative_index      REAL CHECK (relative_index IS NULL OR (relative_index >= 0 AND relative_index <= 1)),
        detail_json         TEXT,
        created_at_utc      TEXT NOT NULL,
        PRIMARY KEY (peak_id, point_id, method, method_version, as_of_utc),
        FOREIGN KEY (peak_id, point_id) REFERENCES peak_points(peak_id, point_id) ON DELETE CASCADE
    );
    """,
    # 15: P6-01, polite web crawler: fetch log, reports (link and metadata) and facts with short quotes
    """
    INSERT INTO data_sources (source_id, name, url, licence, terms_note) VALUES
    ('web_mcr', 'Mountain Conditions Report (ACMG guides'' field reports)', 'https://mountainconditions.ca/',
     'No licence stated; public field observations by certified guides',
     'Store link, date, author, location and rule-extracted facts with at most a 200-character quote; never copies. Raw pages stay in git-ignored data/raw/web/. robots.txt crawl delay 10 s is kept.');

    -- Every page request, including failures and pages refused by robots.txt (http_status NULL).
    CREATE TABLE web_fetches (
        fetch_id      INTEGER PRIMARY KEY,
        source_id     TEXT NOT NULL REFERENCES data_sources(source_id),
        url           TEXT NOT NULL,
        fetched_utc   TEXT NOT NULL,
        http_status   INTEGER,
        sha256        TEXT,
        raw_path      TEXT,
        note          TEXT
    );
    CREATE INDEX web_fetches_url ON web_fetches (url, fetched_utc);

    -- One row per report page: metadata and a link, never the text.
    CREATE TABLE web_reports (
        url             TEXT PRIMARY KEY,
        source_id       TEXT NOT NULL REFERENCES data_sources(source_id),
        report_key      TEXT NOT NULL,
        title           TEXT,
        kind            TEXT,
        location_text   TEXT,
        author          TEXT,
        published_date  TEXT,
        lat             REAL,
        lon             REAL,
        fetched_utc     TEXT NOT NULL,
        parser_version  TEXT NOT NULL,
        UNIQUE (source_id, report_key)
    );

    -- Facts found by the phrase rules, each with a short quote as evidence.
    CREATE TABLE web_facts (
        url              TEXT NOT NULL REFERENCES web_reports(url) ON DELETE CASCADE,
        rule_id          TEXT NOT NULL,
        rule_version     TEXT NOT NULL,
        label            TEXT NOT NULL,
        quote            TEXT NOT NULL CHECK (length(quote) <= 200),
        peak_id          TEXT REFERENCES peaks(peak_id),
        peak_how         TEXT,
        peak_distance_m  REAL,
        method_version   TEXT NOT NULL,
        PRIMARY KEY (url, rule_id)
    );
    """,
    # 16: P6-07a, four global models on pressure levels at each summit, for summit-height values and model spread
    """
    INSERT INTO data_sources (source_id, name, url, licence, terms_note) VALUES
    ('open_meteo_multimodel', 'Open-Meteo, ECMWF IFS, GFS, ICON and GEM on pressure levels',
     'https://open-meteo.com/',
     'CC BY 4.0 (Open-Meteo); model data from ECMWF (CC BY 4.0), NOAA (public domain), DWD (CC BY 4.0) and ECCC (Open Government Licence - Canada)',
     'Attribute "Weather data by Open-Meteo.com" and each model''s provider. Free API tier is non-commercial. Raw responses stay in git-ignored data/raw/.');

    CREATE TABLE mm_fetches (
        fetch_id        INTEGER PRIMARY KEY,
        fetched_utc     TEXT NOT NULL,
        models          TEXT NOT NULL,
        n_locations     INTEGER NOT NULL,
        raw_path        TEXT NOT NULL,
        raw_sha256      TEXT NOT NULL,
        method_version  TEXT NOT NULL
    );

    -- One row per fetch, peak, model, hour and pressure level. Issue time is not given by the API.
    CREATE TABLE mm_levels (
        fetch_id        INTEGER NOT NULL REFERENCES mm_fetches(fetch_id),
        peak_id         TEXT NOT NULL REFERENCES peaks(peak_id) ON DELETE CASCADE,
        model           TEXT NOT NULL,
        valid_time_utc  TEXT NOT NULL,
        level_hpa       INTEGER NOT NULL,
        height_m        REAL NOT NULL,
        temperature_c   REAL,
        wind_kmh        REAL,
        wind_from_deg   REAL,
        PRIMARY KEY (fetch_id, peak_id, model, valid_time_utc, level_hpa)
    );

    CREATE TABLE mm_surface (
        fetch_id                    INTEGER NOT NULL REFERENCES mm_fetches(fetch_id),
        peak_id                     TEXT NOT NULL REFERENCES peaks(peak_id) ON DELETE CASCADE,
        model                       TEXT NOT NULL,
        valid_time_utc              TEXT NOT NULL,
        snowfall_cm                 REAL,
        precipitation_mm            REAL,
        freezing_level_provider_m   REAL,
        PRIMARY KEY (fetch_id, peak_id, model, valid_time_utc)
    );
    """,
    # 17: P6-02, Explor8ion trip reports; a trip's date is when it was climbed, kept apart from a post date
    """
    INSERT INTO data_sources (source_id, name, url, licence, terms_note) VALUES
    ('web_explor8ion', 'Explor8ion (Vern Dewit''s trip reports)', 'https://explor8ion.com/',
     'Copyright Vern Dewit; robots.txt Content-Signal search=yes, ai-train=no, use=reference',
     'Search and reference use only: store link, trip date, place, author and rule-extracted facts with at most a 200-character quote; never copies or photos, never sent to a language model. Raw pages stay in git-ignored data/raw/web/.');

    ALTER TABLE web_reports ADD COLUMN observed_date TEXT;
    """,
    # 18: P6-04, full-text search index (a rebuildable copy of titles, metadata and quotes) and its signature
    """
    CREATE VIRTUAL TABLE search_index USING fts5(
        kind UNINDEXED, ref UNINDEXED, peak_id UNINDEXED, day UNINDEXED, url UNINDEXED,
        title, body, tokenize = 'porter unicode61 remove_diacritics 2'
    );
    CREATE TABLE search_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """,
    # 19: P6-05, posts McKinley captures by hand (pasted text): metadata and rule facts; the text stays in data/raw/captures/
    """
    INSERT INTO data_sources (source_id, name, url, licence, terms_note) VALUES
    ('manual_capture', 'Posts captured by hand (pasted from social media, forums or email)',
     'https://github.com/mckinleytysdal/mountain-software-vo1/blob/main/docs/decisions.md',
     'Other people''s words: private, kept on this PC',
     'The pasted text stays in git-ignored data/raw/captures/; the database keeps link, platform, author as shown, dates, and rule-extracted facts with at most a 200-character quote. Never published or committed.');

    CREATE TABLE captures (
        capture_id      INTEGER PRIMARY KEY,
        sha256          TEXT NOT NULL UNIQUE,
        captured_utc    TEXT NOT NULL,
        url             TEXT,
        platform        TEXT NOT NULL,
        author          TEXT,
        posted_date     TEXT,
        observed_date   TEXT,
        peak_id         TEXT REFERENCES peaks(peak_id),
        note            TEXT,
        raw_path        TEXT NOT NULL,
        n_chars         INTEGER NOT NULL,
        method_version  TEXT NOT NULL
    );

    CREATE TABLE capture_facts (
        capture_id       INTEGER NOT NULL REFERENCES captures(capture_id) ON DELETE CASCADE,
        rule_id          TEXT NOT NULL,
        rule_version     TEXT NOT NULL,
        label            TEXT NOT NULL,
        quote            TEXT NOT NULL CHECK (length(quote) <= 200),
        peak_id          TEXT REFERENCES peaks(peak_id),
        peak_how         TEXT,
        peak_distance_m  REAL,
        method_version   TEXT NOT NULL,
        PRIMARY KEY (capture_id, rule_id)
    );
    """,
    # 20: P6-03, facts a local language model proposed (each quote checked against the text), and every read
    """
    CREATE TABLE llm_reads (
        read_id         INTEGER PRIMARY KEY,
        kind            TEXT NOT NULL CHECK (kind IN ('web_report', 'capture')),
        ref             TEXT NOT NULL,
        text_sha256     TEXT NOT NULL,
        model           TEXT NOT NULL,
        prompt_version  TEXT NOT NULL,
        read_utc        TEXT NOT NULL,
        status          TEXT NOT NULL CHECK (status IN ('ok', 'bad_answer', 'error')),
        n_proposed      INTEGER NOT NULL DEFAULT 0,
        n_kept          INTEGER NOT NULL DEFAULT 0,
        note            TEXT,
        seconds         REAL,
        UNIQUE (kind, ref, text_sha256, model, prompt_version)
    );

    CREATE TABLE llm_facts (
        read_id         INTEGER NOT NULL REFERENCES llm_reads(read_id) ON DELETE CASCADE,
        kind            TEXT NOT NULL,
        ref             TEXT NOT NULL,
        label           TEXT NOT NULL CHECK (label IN ('loaded', 'scoured', 'mixed', 'none_seen')),
        quote           TEXT NOT NULL CHECK (length(quote) <= 200),
        aspect          TEXT,
        place           TEXT,
        peak_id         TEXT REFERENCES peaks(peak_id),
        peak_how        TEXT,
        method_version  TEXT NOT NULL,
        PRIMARY KEY (read_id, quote, label)
    );
    """,
    # 21: P6-11, P6-14 and P6-15: the always-on service's job table, full-range weather grids, satellite scenes
    """
    INSERT INTO data_sources (source_id, name, url, licence, terms_note) VALUES
    ('eccc_hrdps_grid', 'HRDPS 2.5 km full grid (Environment and Climate Change Canada, MSC Datamart)',
     'https://dd.weather.gc.ca/', 'ECCC Data Servers End-use Licence',
     'Attribute "Data Source: Environment and Climate Change Canada". New files are found through the AMQPS announcement service, as the usage policy asks, never by listing folders. Grids stay in git-ignored data/raw/hrdps/.'),
    ('sentinel2_l2a', 'Copernicus Sentinel-2 surface reflectance (Element 84 Earth Search, AWS open data)',
     'https://earth-search.aws.element84.com/v1', 'Copernicus Sentinel data, free and open',
     'Attribute "Contains modified Copernicus Sentinel data [year]". Windows around peaks stay in git-ignored data/raw/sentinel2/.');

    CREATE TABLE service_jobs (
        job              TEXT PRIMARY KEY,
        next_due_utc     TEXT NOT NULL,
        last_start_utc   TEXT,
        last_finish_utc  TEXT,
        last_ok_utc      TEXT,
        last_exit        INTEGER,
        failures         INTEGER NOT NULL DEFAULT 0,
        last_message     TEXT
    );

    CREATE TABLE hrdps_grids (
        issue_time_utc   TEXT NOT NULL,
        lead_hour        INTEGER NOT NULL,
        valid_time_utc   TEXT NOT NULL,
        raw_path         TEXT NOT NULL,
        n_fields         INTEGER NOT NULL,
        size_bytes       INTEGER NOT NULL,
        stored_utc       TEXT NOT NULL,
        method_version   TEXT NOT NULL,
        PRIMARY KEY (issue_time_utc, lead_hour)
    );

    -- One satellite pass over one peak. Percentages are of the window's pixels, 0 to 100.
    CREATE TABLE satellite_scenes (
        peak_id          TEXT NOT NULL REFERENCES peaks(peak_id),
        scene_id         TEXT NOT NULL,
        acquired_utc     TEXT NOT NULL,
        usable_pct       REAL NOT NULL,
        snow_pct         REAL,
        bare_pct         REAL,
        shadow_pct       REAL,
        class_path       TEXT,
        image_path       TEXT,
        source_url       TEXT NOT NULL,
        fetched_utc      TEXT NOT NULL,
        method_version   TEXT NOT NULL,
        PRIMARY KEY (peak_id, scene_id)
    );
    """,
    # 22: P6-16, the local model may also read MIN reports (a new kind means new tables: SQLite cannot change a CHECK)
    """
    CREATE TABLE llm_reads_v2 (
        read_id         INTEGER PRIMARY KEY,
        kind            TEXT NOT NULL CHECK (kind IN ('web_report', 'capture', 'min')),
        ref             TEXT NOT NULL,
        text_sha256     TEXT NOT NULL,
        model           TEXT NOT NULL,
        prompt_version  TEXT NOT NULL,
        read_utc        TEXT NOT NULL,
        status          TEXT NOT NULL CHECK (status IN ('ok', 'bad_answer', 'error')),
        n_proposed      INTEGER NOT NULL DEFAULT 0,
        n_kept          INTEGER NOT NULL DEFAULT 0,
        note            TEXT,
        seconds         REAL,
        UNIQUE (kind, ref, text_sha256, model, prompt_version)
    );

    CREATE TABLE llm_facts_v2 (
        read_id         INTEGER NOT NULL REFERENCES llm_reads_v2(read_id) ON DELETE CASCADE,
        kind            TEXT NOT NULL,
        ref             TEXT NOT NULL,
        label           TEXT NOT NULL CHECK (label IN ('loaded', 'scoured', 'mixed', 'none_seen')),
        quote           TEXT NOT NULL CHECK (length(quote) <= 200),
        aspect          TEXT,
        place           TEXT,
        peak_id         TEXT REFERENCES peaks(peak_id),
        peak_how        TEXT,
        method_version  TEXT NOT NULL,
        PRIMARY KEY (read_id, quote, label)
    );

    INSERT INTO llm_reads_v2 SELECT * FROM llm_reads;
    INSERT INTO llm_facts_v2 SELECT * FROM llm_facts;
    DROP TABLE llm_facts;
    DROP TABLE llm_reads;
    ALTER TABLE llm_reads_v2 RENAME TO llm_reads;
    ALTER TABLE llm_facts_v2 RENAME TO llm_facts;
    """,
    # 23: tighter checks on what people's reports may hold, and the newest model run found through an index (D93)
    """
    CREATE INDEX forecast_snapshots_issue ON forecast_snapshots (issue_time_utc, model, product, cell_id);

    CREATE TRIGGER web_reports_check_insert BEFORE INSERT ON web_reports
    WHEN NEW.lat NOT BETWEEN -90 AND 90 OR NEW.lon NOT BETWEEN -180 AND 180
        OR (NEW.published_date IS NOT NULL AND date(NEW.published_date) IS NOT NEW.published_date)
        OR (NEW.observed_date IS NOT NULL AND date(NEW.observed_date) IS NOT NEW.observed_date)
    BEGIN SELECT RAISE(ABORT, 'web_reports: not a place on the globe, or not a YYYY-MM-DD day'); END;

    CREATE TRIGGER web_reports_check_update BEFORE UPDATE OF lat, lon, published_date, observed_date ON web_reports
    WHEN NEW.lat NOT BETWEEN -90 AND 90 OR NEW.lon NOT BETWEEN -180 AND 180
        OR (NEW.published_date IS NOT NULL AND date(NEW.published_date) IS NOT NEW.published_date)
        OR (NEW.observed_date IS NOT NULL AND date(NEW.observed_date) IS NOT NEW.observed_date)
    BEGIN SELECT RAISE(ABORT, 'web_reports: not a place on the globe, or not a YYYY-MM-DD day'); END;

    CREATE TRIGGER min_submissions_check_insert BEFORE INSERT ON min_submissions
    WHEN NEW.lat NOT BETWEEN -90 AND 90 OR NEW.lon NOT BETWEEN -180 AND 180
        OR strftime('%Y-%m-%dT%H:%M:%SZ', NEW.observed_utc) IS NOT NEW.observed_utc
        OR (NEW.published_utc IS NOT NULL AND strftime('%Y-%m-%dT%H:%M:%SZ', NEW.published_utc) IS NOT NEW.published_utc)
    BEGIN SELECT RAISE(ABORT, 'min_submissions: not a place on the globe, or not a UTC time'); END;

    CREATE TRIGGER min_submissions_check_update BEFORE UPDATE OF lat, lon, observed_utc, published_utc ON min_submissions
    WHEN NEW.lat NOT BETWEEN -90 AND 90 OR NEW.lon NOT BETWEEN -180 AND 180
        OR strftime('%Y-%m-%dT%H:%M:%SZ', NEW.observed_utc) IS NOT NEW.observed_utc
        OR (NEW.published_utc IS NOT NULL AND strftime('%Y-%m-%dT%H:%M:%SZ', NEW.published_utc) IS NOT NEW.published_utc)
    BEGIN SELECT RAISE(ABORT, 'min_submissions: not a place on the globe, or not a UTC time'); END;
    """,
]
