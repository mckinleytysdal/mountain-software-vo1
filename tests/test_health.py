"""P1-01: data coverage and freshness (`mountain status`).

Builds a small in-memory database through db.MIGRATIONS and hand-inserted
rows. No network, no files.
"""

import json
from datetime import UTC, datetime

import pytest

from mountain_software import cli, db
from mountain_software.health.coverage import STALE_AFTER_HOURS, coverage, render_table

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)


def add_route(conn, route_id, region_id="lake_louise", peak_id="victoria", n_points=3):
    conn.execute("INSERT OR IGNORE INTO regions (region_id, name) VALUES (?, ?)", (region_id, region_id.title()))
    if peak_id:
        conn.execute(
            "INSERT OR IGNORE INTO peaks (peak_id, name, region_id) VALUES (?, ?, ?)",
            (peak_id, peak_id.title(), region_id),
        )
    conn.execute(
        """INSERT INTO routes (route_id, name, region_id, peak_id, route_shape, is_timed, n_points_raw,
               n_points_clean, n_points_used, distance_raw_m, distance_m, gain_threshold_m, method_version,
               loaded_at_utc)
           VALUES (?, ?, ?, ?, 'one_way', 0, 10, 10, 10, 1000, 1000, 5, 'test', '2026-12-01T00:00:00Z')""",
        (route_id, route_id.replace("_", " "), region_id, peak_id),
    )
    conn.execute(
        """INSERT INTO route_sources (route_id, source, file_name, file_sha256, download_date, terms_note,
               redistribution_allowed, committed_to_repo)
           VALUES (?, 'test', 'x.gpx', 'abc', '2026-12-01', 'test only', 0, 0)""",
        (route_id,),
    )
    for seq in range(n_points):
        conn.execute(
            """INSERT INTO route_points (route_id, seq, distance_along_m, lat, lon, method_version)
               VALUES (?, ?, ?, 51.4, -116.3, 'test')""",
            (route_id, seq, seq * 250.0),
        )


def add_cell(conn, route_id, cell_id, n_points=3):
    conn.execute(
        """INSERT OR IGNORE INTO weather_cells (cell_id, model, grid_lat, grid_lon, first_seen_utc)
           VALUES (?, 'hrdps', ?, -116.3, '2026-12-01T00:00:00Z')""",
        (cell_id, 51.0 + cell_id / 100),
    )
    for seq in range(n_points):
        conn.execute(
            """INSERT INTO route_point_cells (route_id, seq, model, cell_id, distance_to_cell_m, method_version)
               VALUES (?, ?, 'hrdps', ?, 100, 'test')""",
            (route_id, seq, cell_id),
        )


def add_fetch(conn):
    cur = conn.execute(
        """INSERT INTO weather_fetches (endpoint, product, model, params_json, raw_path, raw_sha256,
               fetched_at_utc, issue_time_note, n_locations)
           VALUES ('test', 'single_run', 'hrdps', '{}', 'x.json', 'abc', '2026-12-01T00:00:00Z', 'test', 1)"""
    )
    return cur.lastrowid


def add_run(conn, cell_id, issue, valid_hours=(0, 1, 2)):
    fetch_id = add_fetch(conn)
    issue_dt = datetime.strptime(issue, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    for h in valid_hours:
        valid = datetime.fromtimestamp(issue_dt.timestamp() + h * 3600, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        conn.execute(
            """INSERT INTO forecast_snapshots (cell_id, model, product, issue_time_utc, issue_time_known,
                   valid_time_utc, lead_hours, fetch_id, method_version)
               VALUES (?, 'hrdps', 'single_run', ?, 1, ?, ?, ?, 'test')""",
            (cell_id, issue, valid, float(h), fetch_id),
        )


def add_stitched(conn, cell_id, valid):
    fetch_id = add_fetch(conn)
    conn.execute(
        """INSERT INTO forecast_snapshots (cell_id, model, product, issue_time_utc, issue_time_known,
               valid_time_utc, lead_hours, fetch_id, method_version)
           VALUES (?, 'hrdps', 'historical_stitched', NULL, 0, ?, NULL, ?, 'test')""",
        (cell_id, valid, fetch_id),
    )


def add_terrain(conn, route_id, n_points=3):
    conn.execute(
        """INSERT OR IGNORE INTO dem_sources (dem_id, name, url, licence, crs, res_m, path, sha256)
           VALUES (1, 'test dem', 'x', 'x', 'EPSG:3979', 30, 'x.tif', 'sha')"""
    )
    for seq in range(n_points):
        conn.execute(
            """INSERT INTO terrain_features (route_id, seq, dem_id, convergence_deg, params_json, method_version)
               VALUES (?, ?, 1, 0, '{}', 'test')""",
            (route_id, seq),
        )


def add_exposure(conn, route_id, method, as_of, n_points=3):
    for seq in range(n_points):
        conn.execute(
            """INSERT INTO exposure_scores (route_id, seq, method, method_version, as_of_utc, window_start_utc,
                   window_end_utc, inputs_json, created_at_utc)
               VALUES (?, ?, ?, 'v1', ?, ?, ?, '{}', ?)""",
            (route_id, seq, method, as_of, as_of, as_of, as_of),
        )


def add_obs(conn, key, wind_effect, route_id=None, nearest_route_id=None):
    conn.execute(
        """INSERT INTO observations (obs_key, source_type, observer, observed_at_utc, time_precision, confidence,
               needs_review, route_id, nearest_route_id, landform, wind_effect, is_negative, fields_json, sentence,
               loaded_at_utc)
           VALUES (?, 'own', 'me', '2026-12-01T00:00:00Z', 'day', 'high', 0, ?, ?, 'ridge', ?, 0, '{}', 's',
                   '2026-12-01T00:00:00Z')""",
        (key, route_id, nearest_route_id, wind_effect),
    )


def full_route(conn, route_id="north_victoria", issue="2026-12-17T00:00:00Z"):
    add_route(conn, route_id)
    add_cell(conn, route_id, 1)
    add_run(conn, 1, issue)
    add_terrain(conn, route_id)


def one(conn, now=NOW):
    rows = coverage(conn, now)
    assert len(rows) == 1
    return rows[0]


def test_empty_database_has_no_rows_and_says_so(conn):
    assert coverage(conn, NOW) == []
    assert render_table([], NOW) == "no routes loaded"


def test_complete_fresh_route_has_counts_age_and_no_flags(conn):
    full_route(conn)
    add_exposure(conn, "north_victoria", "B0", "2026-12-17T06:00:00Z")
    add_exposure(conn, "north_victoria", "M1", "2026-12-17T06:00:00Z")
    add_obs(conn, "a", "loaded", route_id="north_victoria")
    add_obs(conn, "b", "unknown", route_id="north_victoria")
    add_obs(conn, "c", "scoured", nearest_route_id="north_victoria")
    add_obs(conn, "d", "loaded", route_id="other_route_not_loaded")
    r = one(conn)
    assert (r.region_id, r.peak_id, r.peak_name, r.route_id) == ("lake_louise", "victoria", "Victoria", "north_victoria")
    assert r.route_points == 3
    assert r.cells == 1
    assert r.newest_issue_utc == "2026-12-17T00:00:00Z"
    assert r.newest_valid_utc == "2026-12-17T02:00:00Z"
    assert r.data_age_hours == 12.0
    assert r.terrain_rows == 3
    assert r.exposure_runs == 2  # B0 and M1 for one as-of time, not 6 point rows
    assert r.observations == 3
    assert r.labelled_observations == 2
    assert r.flags == ()


def test_data_age_uses_newest_issue_time_not_valid_time(conn):
    # An old run with valid hours far ahead is still old information.
    full_route(conn, issue="2026-12-14T00:00:00Z")
    add_run(conn, 1, "2026-12-14T12:00:00Z", valid_hours=(0, 48, 96))
    r = one(conn)
    assert r.newest_issue_utc == "2026-12-14T12:00:00Z"
    assert r.newest_valid_utc == "2026-12-18T12:00:00Z"
    assert r.data_age_hours == 72.0
    assert "stale" in r.flags


@pytest.mark.parametrize(
    ("issue", "stale"),
    [
        ("2026-12-16T00:00:00Z", False),  # exactly 36 h: not older than the limit
        ("2026-12-15T23:00:00Z", True),  # 37 h
    ],
)
def test_stale_boundary(conn, issue, stale):
    assert STALE_AFTER_HOURS == 36
    full_route(conn, issue=issue)
    assert ("stale" in one(conn).flags) is stale


def test_runs_issued_after_now_are_ignored(conn):
    full_route(conn, issue="2026-12-17T00:00:00Z")
    add_run(conn, 1, "2026-12-17T18:00:00Z")  # after NOW
    r = one(conn)
    assert r.newest_issue_utc == "2026-12-17T00:00:00Z"
    assert r.data_age_hours == 12.0


def test_stitched_values_alone_are_stale(conn):
    add_route(conn, "north_victoria")
    add_cell(conn, "north_victoria", 1)
    add_stitched(conn, 1, "2026-12-17T11:00:00Z")
    add_terrain(conn, "north_victoria")
    r = one(conn)
    assert r.newest_issue_utc is None
    assert r.data_age_hours is None
    assert r.flags == ("stale",)
    assert "no single-run forecast stored" in r.notes


def test_route_without_cells_is_missing(conn):
    add_route(conn, "north_victoria")
    add_terrain(conn, "north_victoria")
    r = one(conn)
    assert r.cells == 0
    assert "missing" in r.flags
    assert "no weather cells" in r.notes


def test_route_without_terrain_is_missing(conn):
    add_route(conn, "north_victoria")
    add_cell(conn, "north_victoria", 1)
    add_run(conn, 1, "2026-12-17T00:00:00Z")
    r = one(conn)
    assert r.flags == ("missing",)
    assert r.notes == ("no terrain features",)


def test_cells_of_other_routes_do_not_count(conn):
    full_route(conn, "north_victoria")
    add_route(conn, "silverhorn", region_id="columbia_icefield", peak_id="athabasca")
    add_cell(conn, "silverhorn", 2)
    add_run(conn, 2, "2026-12-17T11:00:00Z")
    rows = {r.route_id: r for r in coverage(conn, NOW)}
    assert [r.route_id for r in coverage(conn, NOW)] == ["silverhorn", "north_victoria"]  # by region
    assert rows["north_victoria"].newest_issue_utc == "2026-12-17T00:00:00Z"
    assert rows["silverhorn"].data_age_hours == 1.0
    assert rows["silverhorn"].flags == ("missing",)


def test_naive_now_is_rejected(conn):
    with pytest.raises(ValueError):
        coverage(conn, datetime(2026, 12, 17, 12))


def test_table_lists_every_route_and_flag(conn):
    full_route(conn, "north_victoria")
    add_route(conn, "silverhorn", region_id="columbia_icefield", peak_id="athabasca")
    text = render_table(coverage(conn, NOW), NOW)
    assert "north_victoria" in text and "silverhorn" in text
    assert "missing,stale" in text
    assert "silverhorn: no weather cells" in text


def test_cli_status_on_empty_database(tmp_path, capsys):
    assert cli.main(["--db", str(tmp_path / "empty.sqlite"), "status"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0] == "no routes loaded"
    assert "open_meteo_hrdps    never run" in out  # sources section (P1-03)


def test_cli_status_json_has_one_object_per_route(tmp_path, capsys):
    path = tmp_path / "m.sqlite"
    conn = db.connect(path)
    full_route(conn, "north_victoria")
    add_route(conn, "silverhorn", region_id="columbia_icefield", peak_id="athabasca")
    conn.commit()
    conn.close()
    assert cli.main(["--db", str(path), "status", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert isinstance(data, list) and len(data) == 2
    assert {d["route_id"] for d in data} == {"north_victoria", "silverhorn"}
    assert all(isinstance(d["flags"], list) for d in data)


def test_cli_status_json_on_empty_database_is_an_empty_list(tmp_path, capsys):
    assert cli.main(["--db", str(tmp_path / "e.sqlite"), "status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_summit_grid_counts_its_exposure_runs(conn, tmp_path):
    from core_manifest import core_manifest

    from mountain_software.routes import load_all

    load_all(conn, core_manifest(tmp_path), routes_dir=tmp_path)
    grid = next(r for r in coverage(conn, NOW) if r.peak_id == "athabasca" and r.kind == "summit_grid")
    assert grid.exposure_runs == 0
    for method in ("B0", "M1"):
        for point in (0, 1):
            conn.execute(
                """INSERT INTO peak_exposure_scores (peak_id, point_id, method, method_version, as_of_utc,
                   window_start_utc, window_end_utc, data_age_hours, inputs_json, raw_score, relative_index,
                   detail_json, created_at_utc)
                   VALUES ('athabasca', ?, ?, 'v', '2026-12-17T06:00:00Z', '2026-12-14T06:00:00Z',
                           '2026-12-17T06:00:00Z', 6, '{}', 0.5, 0.5, '{}', '2026-12-17T06:00:00Z')""",
                (point, method),
            )
    grid = next(r for r in coverage(conn, NOW) if r.peak_id == "athabasca" and r.kind == "summit_grid")
    assert grid.exposure_runs == 2  # B0 and M1 for one as-of time, not 4 point rows
