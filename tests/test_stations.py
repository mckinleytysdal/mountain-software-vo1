"""Station comparison logic with made-up station and model values (offline)."""

from datetime import UTC, date, datetime, timedelta

import pytest

from fake_openmeteo import FakeOpenMeteo
from mountain_software.validation import stations as st
from mountain_software.weather import collector as col

META = {"stationId": 111, "name": "Test Ridge", "latitude": 51.47, "longitude": -116.35, "elevation": 2745,
        "source": "test", "externalId": "X"}


def fake_measurements(url, params=None):
    t0 = datetime.fromisoformat(params["fromDate"].replace("Z", "+00:00"))
    t1 = datetime.fromisoformat(params["toDate"].replace("Z", "+00:00"))
    out, t = [], t0
    while t <= t1:
        out.append({"stationId": 111, "measurementDateTime": t.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "airTempAvg": -5.0, "windSpeedAvg": 30.0, "windDirAvg": 250, "windSpeedGust": 45.0,
                    "relativeHumidity": 80})
        t += timedelta(hours=1)
    return out


def test_fetch_chunks_and_upserts(conn, tmp_path):
    st.store_station(conn, META)
    n = st.fetch_measurements(conn, 111, date(2026, 9, 1), date(2026, 10, 15), tmp_path, fake_measurements, lambda s: None)
    assert n == 45 * 24
    assert len(list((tmp_path / "avcan/111").glob("*.json"))) == 2  # 31 + 14 days
    st.fetch_measurements(conn, 111, date(2026, 9, 1), date(2026, 9, 2), tmp_path, fake_measurements, lambda s: None)
    assert conn.execute("SELECT COUNT(*) FROM station_obs").fetchone()[0] == 45 * 24


def test_compare_pairs_hours_and_reports_bias(conn, tmp_path):
    st.store_station(conn, META)
    st.fetch_measurements(conn, 111, date(2026, 10, 15), date(2026, 10, 15), tmp_path, fake_measurements, lambda s: None)
    api = FakeOpenMeteo()
    cell = st.station_cell(conn, 111, api, tmp_path)
    assert st.station_cell(conn, 111, api, tmp_path) == cell  # remembered, no second lookup
    col.fetch_stitched(conn, api, [cell], date(2026, 10, 15), date(2026, 10, 15), tmp_path, sleep=lambda s: None)
    res = {(c.variable, c.model_variable): c for c in st.compare(
        conn, 111, datetime(2026, 10, 15, tzinfo=UTC), datetime(2026, 10, 15, 23, tzinfo=UTC))}
    c = res[("wind_speed_kmh", "wind_speed_10m_kmh")]
    assert c.n == 24 and c.station_mean == pytest.approx(30.0)
    assert c.bias == pytest.approx(c.model_mean - 30.0)
    assert res[("wind_from_deg", "wind_direction_700hpa_deg")].n == 24


def test_measurement_time_is_utc():
    assert st.parse_measurement_time("2026-11-08T03:00:00Z") == datetime(2026, 11, 8, 3, tzinfo=UTC)


# ------------------------------------------------------------ P2-03: stations as a routine source

from fake_avcan import FakeStations  # noqa: E402
from mountain_software import cli  # noqa: E402
from mountain_software.health.coverage import render_table  # noqa: E402

NOW = datetime(2026, 12, 18, 1, 0, tzinfo=UTC)
NO_SLEEP = lambda s: None  # noqa: E731


def obs_count(conn):
    return conn.execute("SELECT COUNT(*) FROM station_obs").fetchone()[0]


def test_collect_upserts_last_7_days_for_every_station(conn, tmp_path):
    report = st.collect(conn, FakeStations(), now=NOW, raw_dir=tmp_path, sleep=NO_SLEEP)
    assert report.stations == 3 and not report.errors
    assert obs_count(conn) == 3 * 7 * 24
    first, last = conn.execute("SELECT MIN(valid_time_utc), MAX(valid_time_utc) FROM station_obs").fetchone()
    assert first == "2026-12-12T00:00:00Z" and last == "2026-12-18T23:00:00Z"
    assert (tmp_path / "avcan" / "111" / "2026-12-12_2026-12-18.json").exists()  # raw kept, git-ignored folder


def test_rerun_adds_no_duplicates(conn, tmp_path):
    st.collect(conn, FakeStations(), now=NOW, raw_dir=tmp_path, sleep=NO_SLEEP)
    st.collect(conn, FakeStations(), now=NOW, raw_dir=tmp_path, sleep=NO_SLEEP)
    assert obs_count(conn) == 3 * 7 * 24
    assert [r[0] for r in conn.execute("SELECT status FROM source_runs")] == ["ok", "ok"]


def test_one_station_down_is_partial_and_others_still_collect(conn, tmp_path):
    report = st.collect(conn, FakeStations(broken={129}, missing={1}), now=NOW, raw_dir=tmp_path, sleep=NO_SLEEP)
    assert report.stations == 1 and len(report.errors) == 2
    assert obs_count(conn) == 7 * 24
    (row,) = conn.execute("SELECT source_id, status, rows_written FROM source_runs").fetchall()
    assert tuple(row) == ("avcan_stations", "partial", 7 * 24)


def test_freshness_gives_newest_time_and_age_per_station(conn, tmp_path):
    st.collect(conn, FakeStations(broken={1}), now=NOW, raw_dir=tmp_path, sleep=NO_SLEEP)
    rows = {r["station_id"]: r for r in st.freshness(conn, NOW)}
    assert rows[111]["newest_utc"] == "2026-12-18T23:00:00Z" and rows[111]["rows_7d"] == 7 * 24
    assert rows[1]["newest_utc"] is None and rows[1]["age_hours"] is None
    later = {r["station_id"]: r for r in st.freshness(conn, datetime(2026, 12, 20, 23, tzinfo=UTC))}
    assert later[129]["age_hours"] == 48.0


def test_status_shows_newest_station_time_per_station(conn, tmp_path):
    st.collect(conn, FakeStations(broken={1}), now=NOW, raw_dir=tmp_path, sleep=NO_SLEEP)
    out = render_table([], datetime(2026, 12, 20, 23, tzinfo=UTC), None, st.freshness(conn, datetime(2026, 12, 20, 23, tzinfo=UTC)))
    assert "stations (newest measurement)" in out
    assert " 111  Bosworth Upper   lake_louise  2026-12-18T23:00:00Z  age 48.0 h" in out
    assert "STALE" in out  # 48 h is past the stale limit
    assert "   1  Burstall Pass    burstall     no measurements stored" in out


def test_cli_status_has_station_section(tmp_path, capsys):
    db_path = tmp_path / "m.sqlite"
    assert cli.main(["--db", str(db_path), "status"]) == 0
    out = capsys.readouterr().out
    assert "stations (newest measurement)" in out and "no measurements stored" in out


def test_cli_stations_collect(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(st, "_fetch_json", FakeStations())
    monkeypatch.setattr(st.time, "sleep", NO_SLEEP)
    db_path = tmp_path / "m.sqlite"
    assert cli.main(["--db", str(db_path), "stations", "collect", "--raw-dir", str(tmp_path / "raw")]) == 0
    out = capsys.readouterr().out
    assert "3 of 3 collected" in out
