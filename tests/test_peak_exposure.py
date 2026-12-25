"""P5-04: summit grids scored with B0 and M1 like routes. Synthetic cone DEM, fake weather, no network."""

from datetime import UTC, datetime

import pytest

from fake_openmeteo import FakeOpenMeteo
from mountain_software import cli
from mountain_software.conditions.brief import render_brief
from mountain_software.conditions.summary import summarise
from mountain_software.exposure import index as ex
from mountain_software.terrain.pipeline import TerrainParams, peak_terrain
from mountain_software.viewer import route_map as rm
from mountain_software.weather import collector as col
from test_catalogue import loaded  # noqa: F401  (pytest fixture)
from test_terrain_pipeline import write_cone_dem

NO_SLEEP = lambda s: None  # noqa: E731
LOW = ex.ExposureParams(transport_threshold_kmh=1.0)  # the fake weather is light: let M1 rank something
AS_OF = datetime(2026, 10, 16, 6, tzinfo=UTC)
FEW_DIRS = TerrainParams(sx_dmax_m=(300.0,), wind_directions_deg=tuple(float(d) for d in range(0, 360, 30)))


@pytest.fixture
def grid(loaded, tmp_path):  # noqa: F811
    conn, _ = loaded
    dem = tmp_path / "cone.tif"
    write_cone_dem(dem)
    peak_terrain(conn, "cone_peak", dem_path=dem, params=FEW_DIRS)
    api = FakeOpenMeteo()
    col.discover_cells(conn, api, tmp_path / "raw", sleep=NO_SLEEP)
    for run in ("2026-10-15T00:00", "2026-10-15T12:00", "2026-10-16T00:00", "2026-10-16T12:00"):
        col.fetch_single_run(conn, api, col.cells_for(conn), datetime.strptime(run, "%Y-%m-%dT%H:%M").replace(tzinfo=UTC),
                             tmp_path / "raw", sleep=NO_SLEEP)
    return conn


def test_peak_terrain_stores_sx_for_every_point(grid, tmp_path):
    n = grid.execute("SELECT COUNT(*) FROM peak_point_sx WHERE peak_id = 'cone_peak'").fetchone()[0]
    assert n == 49 * 12
    # The summit sits on the cone top: nothing upwind is higher, so it is never sheltered (Sx <= 0).
    top = [r[0] for r in grid.execute("SELECT sx_deg FROM peak_point_sx WHERE peak_id = 'cone_peak' AND point_id = 0")]
    assert top and max(top) <= 0.5
    # Rerun replaces, never duplicates.
    write_cone_dem(tmp_path / "again.tif")
    peak_terrain(grid, "cone_peak", dem_path=tmp_path / "again.tif", params=FEW_DIRS)
    assert grid.execute("SELECT COUNT(*) FROM peak_point_sx").fetchone()[0] == n


def test_peak_exposure_ranks_the_grid_and_stores_apart_from_routes(grid):
    res = ex.peak_exposure(grid, "cone_peak", AS_OF, LOW, allow_stitched=False)
    assert res.kind == "peak" and len(res.points) == 49
    assert res.data_age_hours == pytest.approx(6.0)  # 00Z run, published by 03Z
    n = ex.store_exposure(grid, res)
    assert n == 98
    rel = [r[0] for r in grid.execute("SELECT relative_index FROM peak_exposure_scores WHERE method = 'M1'")]
    assert min(rel) == 0.0 and max(rel) == 1.0
    assert grid.execute("SELECT COUNT(*) FROM exposure_scores").fetchone()[0] == 0
    ex.store_exposure(grid, res)  # same run again: replaced
    assert grid.execute("SELECT COUNT(*) FROM peak_exposure_scores").fetchone()[0] == 98


def test_peak_exposure_has_no_look_ahead(grid):
    before = [p.m1_net for p in ex.peak_exposure(grid, "cone_peak", AS_OF, LOW).points]
    grid.execute("""UPDATE forecast_snapshots SET wind_speed_700hpa_kmh = 150, wind_speed_10m_kmh = 150
                    WHERE issue_time_utc > '2026-10-16T03:00:00Z'""")
    after = [p.m1_net for p in ex.peak_exposure(grid, "cone_peak", AS_OF, LOW).points]
    assert before == after


def test_peak_exposure_needs_terrain(loaded):  # noqa: F811
    conn, _ = loaded
    with pytest.raises(ValueError, match="summit-grid points with terrain"):
        ex.peak_exposure(conn, "cone_peak", AS_OF)


def test_score_all_reports_each_target(grid):
    rows = ex.score_all(grid, AS_OF, LOW)
    by = {(r["kind"], r["id"]): r for r in rows}
    assert by[("peak", "cone_peak")]["error"] is None and by[("peak", "cone_peak")]["m1_ranked"] == 49
    # The route in this manifest has no terrain yet: not a target, nothing fails.
    assert all(r["kind"] == "peak" for r in rows)


def test_default_as_of_is_now_when_fresh_else_newest_weather(grid):
    fresh_now = datetime(2026, 10, 16, 20, 41, tzinfo=UTC)
    t, why = ex.default_as_of(grid, fresh_now)
    assert t == datetime(2026, 10, 16, 20, tzinfo=UTC) and why.startswith("now")
    later = datetime(2026, 12, 18, 20, tzinfo=UTC)
    t2, why2 = ex.default_as_of(grid, later)
    newest_valid = grid.execute("SELECT MAX(valid_time_utc) FROM forecast_snapshots").fetchone()[0]
    assert t2.strftime("%Y-%m-%dT%H:%M:%SZ") == newest_valid and "newest hour with stored weather" in why2


def test_summary_brief_and_map_use_the_summit_run(grid):
    ex.store_exposure(grid, ex.peak_exposure(grid, "cone_peak", AS_OF, LOW))
    s = summarise(grid, "cone_peak", AS_OF, LOW)
    assert s.exposure_run is None and s.summit_run["as_of_utc"] == "2026-10-16T06:00:00Z"
    assert len(s.summit_points) == 5 and {"point_id", "elev_m", "aspect_deg"} <= set(s.summit_points[0])
    assert not any("no stored exposure run" in c for c in s.caveats)
    text = render_brief(s).markdown
    assert "In the stored exposure run for the cone_peak summit grid" in text and "-facing at about" in text
    pts = rm.summit_points(grid, "cone_peak", "2026-10-16T06:00:00Z")
    assert len(pts) == 49 and {p["colour"] for p in pts} <= set(rm.PALETTE) and pts[0]["data_age_h"] == 6.0
    unranked = rm.summit_points(grid, "cone_peak")
    assert {p["colour"] for p in unranked} == {rm.NO_RANK}


def test_cli_exposure_run_peak_and_all(grid, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(ex, "ExposureParams", lambda **kw: LOW)  # light fake wind
    import sqlite3

    db = str(tmp_path / "copy.sqlite")
    with sqlite3.connect(db) as dst:
        grid.backup(dst)
    assert cli.main(["--db", db, "exposure", "run", "--peak", "cone_peak", "--as-of", "2026-10-16T06:00"]) == 0
    assert "cone_peak summit grid" in capsys.readouterr().out
    assert cli.main(["--db", db, "exposure", "all", "--as-of", "2026-10-16T06:00"]) == 0
    assert "cone_peak (summit grid)" in capsys.readouterr().out


def test_points_with_more_stored_hours_do_not_outrank_the_others(grid):
    """Give half the grid a second cell with the same weather, then drop some of its hours (D87)."""
    old = grid.execute("SELECT cell_id FROM peak_point_cells WHERE peak_id = 'cone_peak' AND point_id = 0").fetchone()[0]
    grid.execute("UPDATE peak_point_cells SET cell_id = ? WHERE peak_id = 'cone_peak'", (old,))
    for table, swap in (("weather_cells", {"cell_id": "999", "grid_lat": "grid_lat + 1"}), ("forecast_snapshots", {"cell_id": "999"})):
        cols = [r[1] for r in grid.execute(f"PRAGMA table_info({table})") if r[1] == "cell_id" or not r[5]]
        grid.execute(f"INSERT INTO {table} ({', '.join(cols)}) SELECT {', '.join(swap.get(c, c) for c in cols)} "
                     f"FROM {table} WHERE cell_id = ?", (old,))
    grid.execute("UPDATE peak_point_cells SET cell_id = 999 WHERE peak_id = 'cone_peak' AND point_id % 2")
    grid.execute("DELETE FROM forecast_snapshots WHERE cell_id = 999 AND valid_time_utc > '2026-10-16T00:00:00Z'")
    short = ex.peak_exposure(grid, "cone_peak", AS_OF, LOW)
    assert len({p.hours_used for p in short.points}) == 1
    grid.execute("DELETE FROM forecast_snapshots WHERE cell_id = ? AND valid_time_utc > '2026-10-16T00:00:00Z'", (old,))
    same = ex.peak_exposure(grid, "cone_peak", AS_OF, LOW)
    assert [p.m1_net for p in short.points] == pytest.approx([p.m1_net for p in same.points])
