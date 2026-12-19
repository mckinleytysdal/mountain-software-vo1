"""P4-01: conditions summary per peak, no look-ahead. Made-up weather, no network."""

from datetime import UTC, datetime, timedelta

import pytest

from gpx_factory import gpx_from_points, straight_line_points
from mountain_software import cli, db
from mountain_software.conditions import summary as cs
from mountain_software.routes import load_all

AS_OF = datetime(2026, 11, 9, 18, tzinfo=UTC)
FMT = "%Y-%m-%dT%H:%M:%SZ"

MANIFEST = """
[[regions]]
region_id = "r"
name = "Test region"

[[peaks]]
peak_id = "grid_peak"
name = "Grid Peak"
region_id = "r"
published_elev_m = 3400
summit_lat = 51.40
summit_lon = -116.30
summit_source = "test"

[[peaks]]
peak_id = "route_peak"
name = "Route Peak"
region_id = "r"
published_elev_m = 3000

[[routes]]
route_id = "walk"
name = "Walk"
region_id = "r"
peak_id = "route_peak"
route_shape = "one_way"
file = "own/walk.gpx"
source = "synthetic"
download_date = "2026-11-01"
terms_note = "test"
"""


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "m.sqlite")
    (tmp_path / "own").mkdir()
    pts = straight_line_points(2000, 50, lat0=51.50, lon0=-116.20, ele0=2000, climb_per_m=0.4)
    (tmp_path / "own/walk.gpx").write_text(gpx_from_points(pts), encoding="utf-8")
    (tmp_path / "manifest.toml").write_text(MANIFEST, encoding="utf-8")
    load_all(c, tmp_path / "manifest.toml")
    c.execute("INSERT INTO weather_cells (cell_id, model, grid_lat, grid_lon, model_elev_m, first_seen_utc) "
              "VALUES (1, 'gem_hrdps_continental', 51.40, -116.30, 1800, 'x'), "
              "(2, 'gem_hrdps_continental', 51.51, -116.20, 1900, 'x')")
    c.execute("INSERT INTO peak_point_cells VALUES ('grid_peak', 0, 'gem_hrdps_continental', 1, 10, 't')")
    c.executemany("INSERT INTO route_point_cells VALUES ('walk', ?, 'gem_hrdps_continental', 2, 10, NULL, 't')",
                  [(r[0],) for r in c.execute("SELECT seq FROM route_points WHERE route_id = 'walk'")])
    c.execute("""INSERT INTO weather_fetches (fetch_id, endpoint, product, model, params_json, raw_path, raw_sha256,
                 fetched_at_utc, issue_time_note, n_locations) VALUES (1, 'x', 'single_run', 'm', '{}', 'x', 'x', 'x', 'x', 1)""")
    c.commit()
    return c


def add_run(conn, cell, issue: datetime, hours=range(-200, 30), wind=30.0, wind_from=270.0, snow=0.5, t2=-2.0, t7=-10.0,
            z7=3000.0, flag=None):
    rows = []
    for h in hours:
        valid = issue + timedelta(hours=h)
        if valid <= issue - timedelta(hours=1) and h < 0:
            pass
        rows.append((cell, issue.strftime(FMT), valid.strftime(FMT), float(h), t2, 10.0, wind_from, snow, wind, wind_from,
                     z7, t7, flag))
    conn.executemany(
        """INSERT INTO forecast_snapshots (cell_id, model, product, issue_time_utc, issue_time_known, valid_time_utc,
               lead_hours, temperature_2m_c, wind_speed_10m_kmh, wind_direction_10m_deg, snowfall_cm,
               wind_speed_700hpa_kmh, wind_direction_700hpa_deg, geopotential_height_700hpa_m, temperature_700hpa_c,
               quality_flag, fetch_id, method_version)
           VALUES (?, 'gem_hrdps_continental', 'single_run', ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 't')""",
        rows,
    )
    conn.commit()


# ------------------------------------------------------------ pure parts


def test_circular_mean_of_350_and_10_is_0():
    mean, agree = cs.circular_mean_deg([350.0, 10.0])
    assert mean == 0.0 and agree == pytest.approx(0.985, abs=0.001)


def test_circular_mean_edge_cases():
    assert cs.circular_mean_deg([]) == (None, 0.0)
    assert cs.circular_mean_deg([90.0, 270.0]) == (None, 0.0)  # opposite winds cancel: no prevailing direction
    assert cs.circular_mean_deg([80.0, 100.0])[0] == pytest.approx(90.0)


def test_summit_temperature_line():
    from mountain_software.exposure.index import HourlyWeather

    w = HourlyWeather(AS_OF, 0, 0, 0, "single_run", AS_OF, z_700_m=3000.0, temp_2m_c=0.0, temp_700_c=-12.0)
    assert cs.summit_temperature(w, 1800.0, 3000.0) == pytest.approx(-12.0)
    # Above 700 hPa: the 700 hPa value with the standard lapse, not the straight line (-18) extended.
    assert cs.summit_temperature(w, 1800.0, 3600.0) == pytest.approx(-12.0 - 0.0065 * 600)
    assert cs.summit_temperature(w, None, 3600.0) is None


def test_summit_temperature_does_not_turn_an_inversion_into_summit_warmth():
    from mountain_software.exposure.index import HourlyWeather

    # Real case (Athabasca, 2026-12-16 19Z): cold valley air under warmer air at 700 hPa.
    w = HourlyWeather(AS_OF, 0, 0, 0, "single_run", AS_OF, z_700_m=2967.0, temp_2m_c=-13.9, temp_700_c=-7.0)
    t = cs.summit_temperature(w, 2607.0, 3491.0)
    assert t == pytest.approx(-7.0 - 0.0065 * 524) and t < -7.0  # the old straight line gave +3.0
    assert cs.summit_temperature(w, 2607.0, 2787.0) == pytest.approx(-10.45)  # below 700 hPa: unchanged


def test_gap_note_with_minutes_in_as_of():
    hours = [AS_OF - timedelta(hours=h) for h in range(24)]
    assert cs.gap_note("x", hours, AS_OF + timedelta(minutes=33, seconds=34), 24, 3.0) is None


# ------------------------------------------------------------ no look-ahead


def test_run_published_after_as_of_is_not_used(conn):
    add_run(conn, 1, AS_OF - timedelta(hours=12), wind=30.0, snow=0.5)
    # Issued at 17Z: with the 3 h publication lag it is known only from 20Z, after as-of 18Z.
    add_run(conn, 1, AS_OF - timedelta(hours=1), wind=99.0, snow=9.0)
    s = cs.summarise(conn, "grid_peak", AS_OF)
    assert s.newest_run_utc == (AS_OF - timedelta(hours=12)).strftime(FMT)
    assert s.wind_max_kmh == 30.0 and s.snowfall_cm["24h"] == pytest.approx(0.5 * 24)
    # One hour later than the lag allows, the new run takes over.
    later = cs.summarise(conn, "grid_peak", AS_OF + timedelta(hours=2))
    assert later.wind_max_kmh == 99.0


def test_values_and_data_age(conn):
    add_run(conn, 1, AS_OF - timedelta(hours=6), wind=30.0, wind_from=350.0)
    add_run(conn, 1, AS_OF - timedelta(hours=18), hours=range(-200, 0), wind=20.0, wind_from=10.0)
    s = cs.summarise(conn, "grid_peak", AS_OF)
    assert s.cell_source == "summit point" and s.data_age_hours == 6.0
    assert s.wind_prevailing_from_deg == 350.0  # the newest run covers the whole 72 h window
    assert s.hours_above_transport == s.wind_hours == 72  # a run published before as-of already covers up to as-of
    assert s.temp_min_c == pytest.approx(-10.0 - 0.0065 * (3400 - 3000), abs=0.05)  # summit above 700 hPa (D74)
    assert s.snowfall_cm == {"24h": 12.0, "72h": 36.0, "7d": 84.0}
    assert not any("hours known" in c or "not yet published" in c for c in s.caveats)


def test_route_peak_uses_highest_route_point_cell(conn):
    add_run(conn, 2, AS_OF - timedelta(hours=6), wind=40.0)
    s = cs.summarise(conn, "route_peak", AS_OF)
    assert s.cell_id == 2 and s.cell_source == "highest route point" and s.wind_max_kmh == 40.0
    assert any("highest route point" in c for c in s.caveats)


def test_missing_weather_gives_caveats_not_exceptions(conn):
    s = cs.summarise(conn, "grid_peak", AS_OF)
    assert s.wind_max_kmh is None and s.snowfall_cm == {}
    assert any("no weather known" in c for c in s.caveats)
    assert any("not mapped to an Avalanche Canada forecast area" in c for c in s.caveats)
    assert any("no stored exposure run" in c for c in s.caveats)
    conn.execute("DELETE FROM peak_point_cells")
    s2 = cs.summarise(conn, "grid_peak", AS_OF)
    assert s2.cell_id is None and any("no weather cell" in c for c in s2.caveats)
    assert "caveat: no weather cell" in cs.render(s2)


def test_gaps_and_flags_become_caveats(conn):
    add_run(conn, 1, AS_OF - timedelta(hours=6), hours=range(-30, 30), flag=None)
    conn.execute("UPDATE forecast_snapshots SET quality_flag = 'wind_speed_range' WHERE valid_time_utc = ?",
                 ((AS_OF - timedelta(hours=10)).strftime(FMT),))
    s = cs.summarise(conn, "grid_peak", AS_OF)
    assert any(c.startswith("snowfall 7d:") for c in s.caveats)
    assert any("1 stored weather rows in this week carry a quality flag" in c for c in s.caveats)
    assert not any(c.startswith("snowfall 24h:") for c in s.caveats)


def test_gap_note_separates_publication_lag_from_real_gaps():
    end = [AS_OF - timedelta(hours=h) for h in range(3, 24)]
    assert "not yet published" in cs.gap_note("x", end, AS_OF, 24, 3.0)
    hole = [AS_OF - timedelta(hours=h) for h in range(24) if h != 10]
    assert cs.gap_note("x", hole, AS_OF, 24, 3.0) == "x: 23 of 24 hours known by this time"
    assert cs.gap_note("x", [AS_OF - timedelta(hours=h) for h in range(24)], AS_OF, 24, 3.0) is None


def test_stale_run_caveat(conn):
    add_run(conn, 1, AS_OF - timedelta(hours=60), hours=range(-200, 80))
    s = cs.summarise(conn, "grid_peak", AS_OF)
    assert s.data_age_hours == 60.0 and any("60 h old" in c for c in s.caveats)


def test_official_forecast_issued_after_as_of_is_not_shown(conn):
    conn.execute("INSERT INTO avcan_areas (area_id, title, geometry_json, raw_path, fetched_utc) VALUES ('A', 'Area A', '{}', 'r', 'x')")
    conn.execute("INSERT INTO peak_forecast_areas VALUES ('grid_peak', 'A', 49, 49, 1, 't', 'x')")
    for issued, valid in (("2026-11-08T23:00:00Z", "2026-11-09T23:00:00Z"), ("2026-11-09T23:00:00Z", "2026-11-10T23:00:00Z")):
        conn.execute("""INSERT INTO avcan_forecasts (area_id, date_issued_utc, valid_until_utc, product_id, title,
                        url, owner, raw_path, fetched_utc, method_version) VALUES ('A', ?, ?, 'p', 't', ?, 'Parks', 'r', 'x', 't')""",
                     (issued, valid, f"https://avalanche.ca/forecasts/{issued}"))
    s = cs.summarise(conn, "grid_peak", AS_OF)
    assert s.official_forecast["issued_utc"] == "2026-11-08T23:00:00Z" and s.official_forecast["valid_at_as_of"]


def test_exposure_top_points_and_no_future_run(conn):
    seqs = [r[0] for r in conn.execute("SELECT seq FROM route_points WHERE route_id = 'walk' ORDER BY seq")]

    def store(as_of, m1):
        conn.executemany(
            """INSERT INTO exposure_scores (route_id, seq, method, method_version, as_of_utc, window_start_utc,
                   window_end_utc, inputs_json, raw_score, relative_index, created_at_utc)
               VALUES ('walk', ?, ?, 'v', ?, ?, ?, '{}', 0, ?, 'x')""",
            [(seq, m, as_of, as_of, as_of, v) for seq in seqs for m, v in (("M1", m1(seq)), ("B0", 1 - seq / len(seqs)))],
        )

    store("2026-11-09T12:00:00Z", lambda seq: seq / len(seqs))
    store("2026-11-09T20:00:00Z", lambda seq: 0.5)  # after as-of: must not be used
    s = cs.summarise(conn, "route_peak", AS_OF)
    assert s.exposure_run["as_of_utc"] == "2026-11-09T12:00:00Z"
    assert len(s.top_points) == 5
    assert all(t["both_at_least"] == min(t["m1_relative"], t["b0_relative"]) for t in s.top_points)
    best = s.top_points[0]["both_at_least"]
    assert best == max(round(min(q / len(seqs), 1 - q / len(seqs)), 3) for q in seqs)


def test_unknown_peak_and_naive_time_are_errors(conn):
    with pytest.raises(ValueError, match="unknown peak"):
        cs.summarise(conn, "nope", AS_OF)
    with pytest.raises(ValueError, match="time zone"):
        cs.summarise(conn, "grid_peak", datetime(2026, 11, 9, 18))


def test_cli_prints_summary(conn, tmp_path, capsys):
    add_run(conn, 1, AS_OF - timedelta(hours=6))
    assert cli.main(["--db", str(tmp_path / "m.sqlite"), "conditions", "summary", "--peak", "grid_peak",
                     "--as-of", "2026-11-09T18:00Z"]) == 0
    out = capsys.readouterr().out
    assert "conditions summary: grid_peak as of 2026-11-09T18:00:00Z (conditions-summary-v2)" in out
    assert "avalanche.ca/forecasts" in out
    assert cli.main(["--db", str(tmp_path / "m.sqlite"), "conditions", "summary", "--peak", "grid_peak",
                     "--as-of", "2026-11-09T18:00Z", "--json"]) == 0
    assert '"method_version": "conditions-summary-v2"' in capsys.readouterr().out


def test_lead_zero_snowfall_gap_is_filled_from_the_previous_published_run(conn):
    from mountain_software.exposure.index import best_available_weather

    # Two 6-hourly runs; HRDPS gives no snowfall at lead 0.
    old, new = AS_OF - timedelta(hours=12), AS_OF - timedelta(hours=6)
    add_run(conn, 1, old, hours=range(0, 13), snow=0.5)
    add_run(conn, 1, new, hours=range(0, 7), snow=0.2)
    conn.execute("UPDATE forecast_snapshots SET snowfall_cm = NULL WHERE valid_time_utc = issue_time_utc")
    wx = {w.valid_time: w for w in best_available_weather(conn, 1, old, AS_OF, AS_OF)}
    assert wx[new].issue_time == new and wx[new].snowfall_cm == 0.5  # borrowed from the older run, same hour
    assert wx[new + timedelta(hours=1)].snowfall_cm == 0.2  # the newest run still wins where it has a value
    # A run not yet published by as_of lends nothing: no look-ahead.
    early = new + timedelta(hours=2)  # the new run is not published until new + 3 h
    wx_early = {w.valid_time: w for w in best_available_weather(conn, 1, old, early, early)}
    assert wx_early[new].issue_time == old and wx_early[new].snowfall_cm == 0.5


def test_peak_outside_every_stored_area_says_so(conn):
    conn.execute("""INSERT INTO avcan_areas (area_id, bbox_json, geometry_json, raw_path, fetched_utc)
                    VALUES ('far', '[0, 0, 1, 1]', '{"type": "Polygon", "coordinates": [[[0,0],[1,0],[1,1],[0,0]]]}',
                            'raw', '2026-11-09T00:00:00Z')""")
    s = cs.summarise(conn, "grid_peak", AS_OF)
    assert any("inside any of the 1 stored forecast areas" in c for c in s.caveats)
