"""P1-02: summit-point peaks (a sample grid instead of a GPX track). No network."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from fake_openmeteo import FakeOpenMeteo
from gpx_factory import gpx_from_points, straight_line_points
from mountain_software import cli
from mountain_software.catalogue import peaks as pk
from mountain_software.geo import haversine_m, initial_bearing_deg
from mountain_software.health.coverage import coverage, render_table
from mountain_software.routes import DEFAULT_MANIFEST, load_all, load_manifest
from mountain_software.terrain.pipeline import peak_terrain
from mountain_software.weather import collector
from test_terrain_pipeline import LAT0, LON0, write_cone_dem

CONE_TOP = (LAT0 + 0.0135, LON0)

MANIFEST = f"""
[[regions]]
region_id = "lake_louise"
name = "Lake Louise"

[[regions]]
region_id = "burstall"
name = "Burstall"

[[peaks]]
peak_id = "cone_peak"
name = "Cone Peak"
region_id = "lake_louise"
summit_lat = {CONE_TOP[0]}
summit_lon = {CONE_TOP[1]}
summit_source = "synthetic test cone"

[[peaks]]
peak_id = "track_peak"
name = "Track Peak"
region_id = "burstall"

[[routes]]
route_id = "walk"
name = "A walk"
region_id = "burstall"
peak_id = "track_peak"
route_shape = "one_way"
file = "own/walk.gpx"
source = "synthetic"
download_date = "2026-12-17"
terms_note = "test"
"""


def write_manifest(tmp_path: Path, text: str = MANIFEST) -> Path:
    (tmp_path / "own").mkdir(exist_ok=True)
    (tmp_path / "own/walk.gpx").write_text(
        gpx_from_points(straight_line_points(1000, 50, lat0=50.70, lon0=-115.30)), encoding="utf-8"
    )
    path = tmp_path / "manifest.toml"
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def loaded(conn, tmp_path):
    result = load_all(conn, write_manifest(tmp_path))
    return conn, result


# ------------------------------------------------------------ the grid (pure)


def test_default_grid_is_summit_plus_six_rings_of_eight():
    pts = pk.summit_grid(51.0, -116.0)
    assert len(pts) == 1 + 6 * 8
    assert [p.point_id for p in pts] == list(range(49))
    assert pts[0].ring == 0 and pts[0].bearing_deg is None and (pts[0].lat, pts[0].lon) == (51.0, -116.0)
    assert sorted({p.ring_m for p in pts}) == [0, 250, 500, 750, 1000, 1250, 1500]


def test_grid_points_lie_at_their_ring_distance_and_bearing():
    lat, lon = 52.18, -117.20
    for p in pk.summit_grid(lat, lon)[1:]:
        assert haversine_m(lat, lon, p.lat, p.lon) == pytest.approx(p.ring_m, abs=0.5)
        diff = abs((initial_bearing_deg(lat, lon, p.lat, p.lon) - p.bearing_deg + 180) % 360 - 180)
        assert diff < 0.05


@pytest.mark.parametrize(("radius", "n"), [(0, 1), (249, 1), (250, 9), (1600, 49), (2000, 65)])
def test_rings_stop_at_the_radius(radius, n):
    assert len(pk.summit_grid(51.0, -116.0, radius_m=radius)) == n


def test_bad_grid_arguments_rejected():
    with pytest.raises(ValueError):
        pk.summit_grid(51.0, -116.0, radius_m=-1)
    with pytest.raises(ValueError):
        pk.summit_grid(51.0, -116.0, spacing_m=0)


# ------------------------------------------------------------ manifest checks


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("summit_lon = -116.3\n", "", "both summit_lat and summit_lon"),
        ('summit_source = "synthetic test cone"\n', "", "summit_source is required"),
        ('summit_source = "synthetic test cone"\n', 'summit_source = "x"\nsample_radius_m = 0\n', "must be positive"),
        ("summit_lat = 51.4135", "summit_lat = 95.0", "out of range"),
        ('peak_id = "track_peak"\nname = "Track Peak"\nregion_id = "burstall"',
         'peak_id = "track_peak"\nname = "Track Peak"\nregion_id = "nowhere"', "unknown region"),
        ('peak_id = "track_peak"\nroute_shape', 'peak_id = "no_such_peak"\nroute_shape', "unknown peak"),
    ],
)
def test_manifest_peak_errors(tmp_path, old, new, message):
    assert old in MANIFEST
    with pytest.raises(ValueError, match=message):
        load_manifest(write_manifest(tmp_path, MANIFEST.replace(old, new)))


def test_real_manifest_gives_every_peak_a_summit_grid():
    manifest = load_manifest(DEFAULT_MANIFEST)
    peaks = manifest["peaks"]
    ids = {p["peak_id"] for p in peaks}
    assert {"athabasca", "victoria_north", "sir_douglas"} <= ids and len(ids) == 52  # plus the 11,000ers (D77)
    for p in peaks:
        assert p["summit_source"].strip()
        region = {"athabasca": (52.0, 52.4), "victoria_north": (51.3, 51.5), "sir_douglas": (50.6, 50.8)}.get(
            p["peak_id"], (49.8, 53.4))
        assert region[0] < p["summit_lat"] < region[1]
        assert -119.6 < p["summit_lon"] < -114.8


# ------------------------------------------------------------ loading


def test_summit_only_peak_gets_points_and_summit_columns(loaded):
    conn, result = loaded
    assert result.peak_points == {"cone_peak": 49}
    assert conn.execute("SELECT COUNT(*) FROM peak_points WHERE peak_id = 'cone_peak'").fetchone()[0] == 49
    assert conn.execute("SELECT COUNT(*) FROM peak_points WHERE peak_id = 'track_peak'").fetchone()[0] == 0
    row = conn.execute("SELECT summit_lat, summit_lon, sample_radius_m, summit_source FROM peaks WHERE peak_id = 'cone_peak'").fetchone()
    assert tuple(row) == (CONE_TOP[0], CONE_TOP[1], 1500.0, "synthetic test cone")
    assert conn.execute("SELECT method_version FROM peak_points LIMIT 1").fetchone()[0] == pk.METHOD_VERSION


def test_reload_makes_no_duplicates_and_keeps_downstream_rows(loaded, tmp_path):
    conn, _ = loaded
    collector.discover_cells(conn, FakeOpenMeteo(), tmp_path / "raw", sleep=lambda s: None)
    links = conn.execute("SELECT COUNT(*) FROM peak_point_cells").fetchone()[0]
    assert links == 49
    again = load_all(conn, tmp_path / "manifest.toml")
    assert again.peak_points == {"cone_peak": None}
    assert conn.execute("SELECT COUNT(*) FROM peak_points").fetchone()[0] == 49
    assert conn.execute("SELECT COUNT(*) FROM peak_point_cells").fetchone()[0] == links


def test_moved_summit_rebuilds_the_grid_and_drops_old_links(loaded, tmp_path):
    conn, _ = loaded
    collector.discover_cells(conn, FakeOpenMeteo(), tmp_path / "raw", sleep=lambda s: None)
    moved = MANIFEST.replace(f"summit_lat = {CONE_TOP[0]}", "summit_lat = 51.45")
    result = load_all(conn, write_manifest(tmp_path, moved))
    assert result.peak_points == {"cone_peak": 49}
    assert conn.execute("SELECT lat FROM peak_points WHERE point_id = 0").fetchone()[0] == 51.45
    assert conn.execute("SELECT COUNT(*) FROM peak_point_cells").fetchone()[0] == 0


# ------------------------------------------------------------ weather cells


def test_peak_points_get_weather_cells(loaded, tmp_path):
    conn, _ = loaded
    fake = FakeOpenMeteo()
    report = collector.discover_cells(conn, fake, tmp_path / "raw", sleep=lambda s: None)
    assert not report.errors
    n_route = conn.execute("SELECT COUNT(*) FROM route_points").fetchone()[0]
    assert conn.execute("SELECT COUNT(*) FROM route_point_cells").fetchone()[0] == n_route
    rows = conn.execute("SELECT DISTINCT cell_id FROM peak_point_cells WHERE peak_id = 'cone_peak'").fetchall()
    assert len(rows) >= 2  # a 3 km wide grid spans more than one 0.025-degree fake cell
    regions = collector.cell_counts_by_region(conn)
    assert regions["lake_louise"] == len(rows)
    lake_cells = {c.cell_id for c in collector.cells_for(conn, ["lake_louise"])}
    assert lake_cells == {r[0] for r in rows}
    # Rerun: nothing left to ask.
    calls = len(fake.calls)
    collector.discover_cells(conn, fake, tmp_path / "raw", sleep=lambda s: None)
    assert len(fake.calls) == calls


def test_route_limited_discovery_skips_peak_points(loaded, tmp_path):
    conn, _ = loaded
    collector.discover_cells(conn, FakeOpenMeteo(), tmp_path / "raw", route_ids=["walk"], sleep=lambda s: None)
    assert conn.execute("SELECT COUNT(*) FROM peak_point_cells").fetchone()[0] == 0
    collector.discover_cells(conn, FakeOpenMeteo(), tmp_path / "raw", peak_ids=["cone_peak"], sleep=lambda s: None)
    assert conn.execute("SELECT COUNT(*) FROM peak_point_cells").fetchone()[0] == 49


# ------------------------------------------------------------ terrain


def test_peak_terrain_from_a_synthetic_dem(loaded, tmp_path):
    conn, _ = loaded
    dem_path = tmp_path / "cone.tif"
    write_cone_dem(dem_path)
    summary = peak_terrain(conn, "cone_peak", dem_path=dem_path)
    assert summary["points"] == 49 and summary["points_outside_dem"] == 0
    rows = {r["point_id"]: r for r in conn.execute("SELECT * FROM peak_terrain_features WHERE peak_id = 'cone_peak'")}
    assert len(rows) == 49
    assert rows[0]["dem_elev_m"] == pytest.approx(2600, abs=5)  # summit on the cone top
    assert max(rows.values(), key=lambda r: r["dem_elev_m"])["point_id"] == 0
    # Ring 2 (500 m) due south faces south, on the 21.8 degree cone slope.
    south = next(r for r in pk.summit_grid(*CONE_TOP) if r.ring == 2 and r.bearing_deg == 180.0)
    assert rows[south.point_id]["slope_deg"] == pytest.approx(21.8, abs=0.5)
    assert abs((rows[south.point_id]["aspect_true_deg"] - 180 + 180) % 360 - 180) < 3
    peak_terrain(conn, "cone_peak", dem_path=dem_path)
    assert conn.execute("SELECT COUNT(*) FROM peak_terrain_features").fetchone()[0] == 49
    # Route terrain untouched.
    assert conn.execute("SELECT COUNT(*) FROM terrain_features").fetchone()[0] == 0


def test_peak_terrain_needs_points(conn):
    with pytest.raises(ValueError, match="no peak points"):
        peak_terrain(conn, "nothing")


# ------------------------------------------------------------ status


def test_status_lists_summit_grid_peaks(loaded, tmp_path):
    conn, _ = loaded
    collector.discover_cells(conn, FakeOpenMeteo(), tmp_path / "raw", sleep=lambda s: None)
    dem_path = tmp_path / "cone.tif"
    write_cone_dem(dem_path)
    peak_terrain(conn, "cone_peak", dem_path=dem_path)
    now = datetime(2026, 12, 17, 12, tzinfo=UTC)
    rows = coverage(conn, now)
    assert [(r.kind, r.route_id, r.peak_id) for r in rows] == [
        ("route", "walk", "track_peak"),
        ("summit_grid", None, "cone_peak"),
    ]
    grid = rows[1]
    assert grid.route_points == 49 and grid.cells >= 2 and grid.terrain_rows == 49
    assert grid.flags == ("stale",)  # no forecast stored yet, but nothing missing
    text = render_table(rows, now)
    assert "cone_peak (summit grid)" in text


def test_cli_routes_load_and_status_json(tmp_path, capsys):
    db_path = tmp_path / "m.sqlite"
    manifest = write_manifest(tmp_path)
    assert cli.main(["--db", str(db_path), "routes", "load", "--manifest", str(manifest)]) == 0
    assert "cone_peak                  summit grid 49 peak points" in capsys.readouterr().out
    assert cli.main(["--db", str(db_path), "status", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [d["kind"] for d in data] == ["route", "summit_grid"]
