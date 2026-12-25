"""P6-08: every terrain cell scored, and the topo map page. Synthetic DEM, fake weather, no network."""

import base64
import json
import math
import re
import zlib
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import transform

from fake_openmeteo import FakeOpenMeteo
from mountain_software import cli
from mountain_software.exposure import index as ex
from mountain_software.exposure import surface as sf
from mountain_software.terrain import features as tf
from mountain_software.terrain.pipeline import peak_terrain
from mountain_software.terrain.surface import sx_grid
from mountain_software.viewer import topo_map as tm
from mountain_software.viewer.route_map import danger_scale_like
from mountain_software.weather import collector as col
from test_catalogue import loaded  # noqa: F401  (pytest fixture)

AS_OF = datetime(2026, 10, 16, 6, tzinfo=UTC)
LOW = ex.ExposureParams(transport_threshold_kmh=1.0)  # the fake weather is light: let M1 rank something
CRS, RES = "EPSG:3979", 30.0


def rough_ground(n: int, seed: int = 4) -> np.ndarray:
    """Smooth random hills, so every direction and slope occurs."""
    from scipy import ndimage

    noise = ndimage.gaussian_filter(np.random.default_rng(seed).normal(size=(n, n)), 5)
    return 2500 + 400 * noise / np.abs(noise).max()


@pytest.fixture
def hills(loaded, tmp_path):  # noqa: F811
    conn, _ = loaded
    lat, lon = conn.execute("SELECT summit_lat, summit_lon FROM peaks WHERE peak_id = 'cone_peak'").fetchone()
    (cx,), (cy,) = transform("EPSG:4326", CRS, [lon], [lat])
    n = 141
    path = tmp_path / "hills.tif"
    with rasterio.open(path, "w", driver="GTiff", height=n, width=n, count=1, dtype="float32", crs=CRS, nodata=-32767,
                       transform=from_origin(cx - n / 2 * RES, cy + n / 2 * RES, RES, RES)) as dst:
        dst.write(rough_ground(n).astype("float32"), 1)
    peak_terrain(conn, "cone_peak", dem_path=path)
    api = FakeOpenMeteo()
    col.discover_cells(conn, api, tmp_path / "raw", sleep=lambda s: None)
    for run in (datetime(2026, 10, 15, tzinfo=UTC), datetime(2026, 10, 16, tzinfo=UTC), datetime(2026, 10, 16, 12, tzinfo=UTC)):
        col.fetch_single_run(conn, api, col.cells_for(conn), run, tmp_path / "raw", sleep=lambda s: None)
    # Turn the wind through the compass, so the interpolation between Sx directions is exercised.
    conn.execute("""UPDATE forecast_snapshots SET
        wind_direction_10m_deg = (CAST(strftime('%H', valid_time_utc) AS INTEGER) * 37 + 5) % 360,
        wind_direction_700hpa_deg = (CAST(strftime('%H', valid_time_utc) AS INTEGER) * 37 + 25) % 360""")
    conn.commit()
    return conn


def test_sx_grid_equals_the_scalar_sx():
    z = rough_ground(60)
    z[20, 30] = np.nan  # a hole in the DEM stops a ray in both versions
    dirs = [0.0, 47.3, 180.0, 291.9]
    grid = sx_grid(z, RES, dirs, 300.0)
    rng = np.random.default_rng(1)
    beside_the_hole = [(20 + a, 30 + b) for a in range(-6, 7) for b in range(-6, 7)]
    for r, c in [*beside_the_hole, *rng.integers(10, 50, size=(60, 2))]:
        for k, d in enumerate(dirs):
            want = tf.sx(z, r, c, RES, d, 300.0)
            assert (math.isnan(want) and math.isnan(grid[k, r, c])) or grid[k, r, c] == pytest.approx(want, abs=1e-4)
    assert np.isnan(grid[:, :10, :]).all() and np.isnan(grid[:, :, -10:]).all()  # the biased edge is left out


def test_surface_equals_score_point_at_any_cell(hills):
    t = sf.peak_terrain_surface(hills, "cone_peak", LOW)
    start = AS_OF - timedelta(hours=72)
    w = sf.score_window(hills, t, start, AS_OF, AS_OF, LOW)
    assert w.hours_used > 12 and np.isfinite(w.m1_net).any()
    for r, c in np.random.default_rng(2).integers(12, 128, size=(25, 2)):
        cell = int(t.cell[r, c])
        z_cell = hills.execute("SELECT model_elev_m FROM weather_cells WHERE cell_id = ?", (cell,)).fetchone()[0]
        wx = ex.best_available_weather(hills, cell, start, AS_OF, AS_OF, wind_level="blend")
        before = ex.best_available_weather(hills, cell, start - timedelta(hours=72), start, AS_OF, wind_level="blend")
        want = ex.score_point(ex.blend_for_height(wx, t.grid.z[r, c], z_cell), float(t.aspect_true[r, c]),
                              dict(zip(t.directions, t.sx[:, r, c].astype(float))), LOW, before)
        assert w.m1_net[r, c] == pytest.approx(want.m1_net, rel=1e-4, abs=1e-6)
        assert w.b0[r, c] == pytest.approx(want.b0_leeward_fraction)


def test_rank_matches_relative_rank_and_leaves_out_calm_cells(hills):
    v = np.array([[3.0, 1.0, 1.0], [np.nan, 7.0, 2.0]])
    assert [None if np.isnan(x) else pytest.approx(x) for x in sf.rank(v).ravel()] == ex.relative_rank(
        [None if np.isnan(x) else x for x in v.ravel()])
    assert np.isnan(sf.rank(np.full((2, 2), 4.0))).all()
    t = sf.peak_terrain_surface(hills, "cone_peak")
    w = sf.score_window(hills, t, AS_OF - timedelta(hours=72), AS_OF, AS_OF, ex.ExposureParams(transport_threshold_kmh=500.0))
    assert not w.moved.any() and w.transport_hours == 0 and np.isnan(w.m1_rank).all()


def test_forecast_window_has_no_look_ahead(hills):
    t = sf.peak_terrain_surface(hills, "cone_peak", LOW)
    args = (hills, t, AS_OF, AS_OF + timedelta(hours=24), AS_OF, LOW)
    before = sf.score_window(*args)
    assert before.is_forecast and before.hours_used == 24 and before.data_age_hours == pytest.approx(6.0)
    # The 12Z run is not published yet at 06Z: changing it must change nothing.
    hills.execute("UPDATE forecast_snapshots SET wind_speed_700hpa_kmh = 150 WHERE issue_time_utc > '2026-10-16T03:00:00Z'")
    np.testing.assert_array_equal(sf.score_window(*args).m1_net, before.m1_net)
    hills.execute("UPDATE forecast_snapshots SET wind_speed_700hpa_kmh = 150 WHERE issue_time_utc = '2026-10-16T00:00:00Z'")
    assert not np.array_equal(sf.score_window(*args).m1_net, before.m1_net, equal_nan=True)


def test_missing_or_changed_dem_says_what_to_run(hills):
    with pytest.raises(ValueError, match="no terrain yet"):
        sf.peak_terrain_surface(hills, "nowhere")
    hills.execute("UPDATE dem_sources SET sha256 = 'other'")
    with pytest.raises(ValueError, match="mountain terrain compute"):
        sf.peak_terrain_surface(hills, "cone_peak")


def _unpack(payload: dict, name: str) -> np.ndarray:
    layer = payload["layers"][name]
    raw = zlib.decompress(base64.b64decode(payload["blob"]))
    kind = {"i2": "<i2", "u2": "<u2", "u1": "u1", "i1": "i1"}[layer["type"]]
    return np.frombuffer(raw, kind, layer["n"], layer["at"]).reshape(payload["shape"])


def test_payload_round_trips_the_scores(hills):
    p = tm.build(hills, "cone_peak", AS_OF, LOW)
    t = sf.peak_terrain_surface(hills, "cone_peak", LOW)
    w = sf.score_window(hills, t, AS_OF - timedelta(hours=72), AS_OF, AS_OF, LOW)
    m1, ok = _unpack(p, "m1_0"), w.moved & np.isfinite(w.m1_rank)
    assert ok.any() and np.abs(m1[ok] / 250 - w.m1_rank[ok]).max() <= 0.004 + 1e-9
    np.testing.assert_array_equal(np.minimum(4, m1[ok] // 50), np.minimum(4, np.floor(w.m1_rank[ok] * 5 + 1e-9)))  # same fifths
    assert np.abs(_unpack(p, "aspect") / 100 - t.aspect_true)[np.isfinite(t.aspect_true)].max() <= 0.0051
    assert (m1[~np.isfinite(w.m1_net)] == tm.NONE).all()
    assert (_unpack(p, "elev") == np.round(t.grid.z)).all()
    assert [x["forecast"] for x in p["windows"]] == [False, True, True]
    assert p["windows"][0]["data_age_h"] == 6.0 and p["avcan"] == "https://avalanche.ca/forecasts"


def test_overlay_sits_within_half_a_cell(hills):
    """The browser stretches the picture between its corners and reads clicks with a linear fit: both must land true."""
    t = sf.peak_terrain_surface(hills, "cone_peak", LOW)
    place, (h, w) = tm.placement(t.grid), t.grid.z.shape
    x, y = tm._mercator(*np.array(place["corners"]).T)
    for r, c in ((0, 0), (h // 2, w // 2), (h - 1, 5), (30, w - 1)):
        lon, lat = tm._lonlat(t.grid, [r], [c])
        mx, my = tm._mercator(lon, lat)
        dx, dy = float(mx[0]) - place["origin"][0], float(my[0]) - place["origin"][1]
        assert np.dot(place["row"], [dx, dy, 1]) == pytest.approx(r, abs=0.1)
        assert np.dot(place["col"], [dx, dy, 1]) == pytest.approx(c, abs=0.1)
        u, v = (c + 0.5) / w, (r + 0.5) / h
        quad = [(1 - u) * (1 - v) * q[0] + u * (1 - v) * q[1] + u * v * q[2] + (1 - u) * v * q[3] for q in (x, y)]
        cell = abs(x[1] - x[0]) / w
        assert math.hypot(quad[0] - mx[0], quad[1] - my[0]) < 0.5 * cell


def test_reports_respect_date_distance_and_link(hills):
    lat, lon = hills.execute("SELECT summit_lat, summit_lon FROM peaks WHERE peak_id = 'cone_peak'").fetchone()
    add = """INSERT INTO web_reports (url, source_id, report_key, title, kind, location_text, author, published_date, lat, lon,
             fetched_utc, parser_version) VALUES (?, 'web_mcr', ?, ?, 'x', '', 'a', ?, ?, ?, 'x', 'x')"""
    hills.executemany(add, [
        ("https://example.org/1", "1", "</script><b>near", "2026-10-10", lat, lon),
        ("javascript:alert(1)", "2", "bad link", "2026-10-11", lat, lon),
        ("https://example.org/3", "3", "later", "2026-10-17", lat, lon),
        ("https://example.org/4", "4", "far", "2026-10-10", lat + 1, lon)])
    got = tm.reports_near(hills, lat, lon, AS_OF)
    assert [(r["title"], r["url"]) for r in got] == [("bad link", None), ("</script><b>near", "https://example.org/1")]
    html = tm.render(tm.build(hills, "cone_peak", AS_OF, LOW))
    data = re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S).group(1)
    assert json.loads(data)["reports"][1]["title"] == "</script><b>near" and "__DATA__" not in html


def test_reports_known_at_the_time_and_reviewed_labels(hills):
    lat, lon = hills.execute("SELECT summit_lat, summit_lon FROM peaks WHERE peak_id = 'cone_peak'").fetchone()
    region = hills.execute("SELECT region_id FROM peaks WHERE peak_id = 'cone_peak'").fetchone()[0]
    for sid, seen, published in (("ok", "2026-10-15T20:00:00Z", "2026-10-15T22:00:00Z"),
                                 ("later today", "2026-10-16T18:00:00Z", "2026-10-16T19:00:00Z"),
                                 ("published later", "2026-10-15T20:00:00Z", "2026-10-17T00:00:00Z"),
                                 ("rejected", "2026-10-14T20:00:00Z", None)):
        hills.execute("""INSERT INTO min_submissions (submission_id, observed_utc, published_utc, lat, lon, region_id, title, url,
                         obs_types, wind_json, raw_path, fetched_utc, method_version)
                         VALUES (?, ?, ?, ?, ?, ?, ?, 'https://example.org', '[]', '{}', 'x', 'x', 'x')""",
                      (sid, seen, published, lat, lon, region, sid))
    def label(sid, rule, proposed, status, final=None):
        cols = {"submission_id": sid, "rule_id": rule, "rule_version": "x", "proposed_wind_effect": proposed,
                "evidence_quote": "x", "match_kind": "region", "review_status": status, "final_wind_effect": final}
        need = [r["name"] if hasattr(r, "keys") else r[1] for r in hills.execute("PRAGMA table_info(label_candidates)")
                if r[3] and r[4] is None and not r[5] and r[1] not in cols]
        cols.update({n: "x" for n in need})
        hills.execute(f"INSERT INTO label_candidates ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", list(cols.values()))
    label("ok", "a", "loaded", "accepted", "scoured")
    label("ok", "b", "mixed", "todo")
    label("rejected", "a", "loaded", "rejected")
    got = {r["title"]: (r["wind"], r["reviewed"]) for r in tm.reports_near(hills, lat, lon, AS_OF)}
    assert got == {"ok": ("scoured", True), "rejected": ("", False)}


def _two_cells(conn):
    """Give the right half of the map a weather cell of its own, with the same weather."""
    t = sf.peak_terrain_surface(conn, "cone_peak", LOW)
    old = int(t.cell[70, 70])
    cols = [r[1] for r in conn.execute("PRAGMA table_info(weather_cells)")]
    other = 999
    conn.execute(f"INSERT INTO weather_cells ({', '.join(cols)}) SELECT "
                 + ", ".join({"cell_id": "999", "grid_lat": "grid_lat + 1"}.get(c, c) for c in cols)
                 + " FROM weather_cells WHERE cell_id = ?", (old,))
    fcols = [r[1] for r in conn.execute("PRAGMA table_info(forecast_snapshots)") if not r[5]]
    conn.execute(f"INSERT INTO forecast_snapshots ({', '.join(fcols)}) SELECT "
                 + ", ".join("999" if c == "cell_id" else c for c in fcols) + " FROM forecast_snapshots WHERE cell_id = ?", (old,))
    t.cell[:, 71:] = other
    t.cell[:, :71] = old
    return t, other


def test_only_hours_that_every_weather_cell_has_are_summed(hills):
    t, other = _two_cells(hills)
    args = (hills, t, AS_OF, AS_OF + timedelta(hours=24), AS_OF, LOW)
    full = sf.score_window(*args)
    hills.execute("DELETE FROM forecast_snapshots WHERE cell_id = ? AND valid_time_utc > '2026-10-16T12:00:00Z'", (other,))
    part = sf.score_window(*args)
    assert (full.hours_used, part.hours_used) == (24, 6)
    # Both halves now sum the same 6 hours: the half with all its weather equals a 6 h window.
    six = sf.score_window(hills, t, AS_OF, AS_OF + timedelta(hours=6), AS_OF, LOW)
    np.testing.assert_allclose(part.m1_net, six.m1_net)


def test_missing_wind_is_no_weather_and_not_calm(hills):
    t, other = _two_cells(hills)
    hills.execute("UPDATE forecast_snapshots SET wind_speed_700hpa_kmh = NULL WHERE cell_id = ?", (other,))
    w = sf.score_window(hills, t, AS_OF, AS_OF + timedelta(hours=24), AS_OF, LOW)
    assert np.isnan(w.m1_net[:, 71:]).all() and np.isfinite(w.m1_net[20:120, 20:71]).all() and w.hours_used == 24
    assert tm._window_info("x", w, t.scored, t.aspect_true)["no_weather"]


def test_stitched_snow_history_is_reported(hills):
    t = sf.peak_terrain_surface(hills, "cone_peak", LOW)
    args = (hills, t, AS_OF, AS_OF + timedelta(hours=24), AS_OF, LOW)
    assert sf.score_window(*args).stitched_fraction == 0
    hills.execute("""UPDATE forecast_snapshots SET product = 'historical_stitched', issue_time_utc = NULL,
                     issue_time_known = 0, lead_hours = NULL
                     WHERE issue_time_utc = '2026-10-15T00:00:00Z' AND valid_time_utc < '2026-10-15T20:00:00Z'""")
    assert sf.score_window(*args).stitched_fraction > 0


def test_colours_are_nothing_like_the_danger_scale():
    for c in (*tm.ASPECT_COLOURS, *tm.SLOPE_COLOURS, *tm.COMPARE_COLOURS):
        assert danger_scale_like(c) is None, c


def test_page_shows_the_required_context():
    page = tm.TEMPLATE.read_text(encoding="utf-8")
    for words in ("not a hazard rating", "official Avalanche Canada forecast", "Newest model run used: ", "Forecast", "km/h"):
        assert words in page
    # Every script and stylesheet from a CDN is pinned and checksummed.
    assert re.findall(r"unpkg\.com/maplibre-gl@([\d.]+)/", page) == ["5.24.2", "5.24.2"]
    assert page.count('integrity="sha384-') == 2


def test_cli_export_writes_a_page_or_says_why(hills, tmp_path, capsys):
    import sqlite3

    disk = tmp_path / "m.sqlite"
    hills.commit()
    with sqlite3.connect(disk) as out:
        hills.backup(out)
    page = tmp_path / "out" / "map.html"
    base = ["--db", str(disk), "topo", "export", "--as-of", "2026-10-16T06"]
    assert cli.main([*base, "--peak", "cone_peak", "--out", str(page)]) == 0
    assert "Any direction: turn the compass" in page.read_text(encoding="utf-8")
    assert cli.main([*base, "--peak", "nowhere", "--out", str(tmp_path / "no.html")]) == 1
    assert "mountain terrain compute" in capsys.readouterr().err
