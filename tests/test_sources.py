"""P1-03: source registry, run log and quality flags. No network."""

import copy
import sqlite3
from datetime import UTC, date, datetime

import pytest

from fake_openmeteo import FakeOpenMeteo
from mountain_software import cli
from mountain_software.health.coverage import coverage, render_table
from mountain_software.health.quality import LIMITS, range_flag
from mountain_software.health.sources import logged_run, sources_summary
from mountain_software.weather import collector as col
from mountain_software.weather import openmeteo as om
from test_weather_collector import NO_SLEEP
from test_weather_collector import loaded, raw_dir  # noqa: F401  (pytest fixtures)

NOW = datetime(2026, 11, 18, 14, tzinfo=UTC)
SEEDED = {"open_meteo_hrdps", "nrcan_mrdem30", "avcan_stations", "avcan_forecasts", "avcan_min", "own_observations",
          "web_mcr", "open_meteo_multimodel", "web_explor8ion", "manual_capture", "eccc_hrdps_grid",
          "sentinel2_l2a"}


def runs(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM source_runs ORDER BY run_id")]


# ------------------------------------------------------------ registry


def test_every_seeded_source_has_licence_and_terms(conn):
    rows = conn.execute("SELECT source_id, name, url, licence, terms_note FROM data_sources").fetchall()
    assert {r["source_id"] for r in rows} == SEEDED
    for r in rows:
        assert r["name"].strip() and r["url"].startswith("https://")
        assert len(r["licence"].strip()) > 10, r["source_id"]
        assert len(r["terms_note"].strip()) > 10, r["source_id"]


def test_a_source_without_licence_is_refused(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO data_sources VALUES ('x', 'X', 'https://x', ' ', 'terms')")


def test_run_status_must_be_known(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO source_runs (source_id, started_utc, finished_utc, status) VALUES ('nrcan_mrdem30', 'a', 'b', 'maybe')"
        )


# ------------------------------------------------------------ run log


def test_logged_run_statuses(conn):
    with logged_run(conn, "nrcan_mrdem30", "nothing to do"):
        pass
    with logged_run(conn, "nrcan_mrdem30", "some rows, one error") as run:
        run.rows_written, run.errors = 5, ["one tile failed"]
    with logged_run(conn, "nrcan_mrdem30", "error, no rows") as run:
        run.errors.append("all failed")
    got = [(r["status"], r["rows_written"]) for r in runs(conn)]
    assert got == [("ok", 0), ("partial", 5), ("failed", 0)]
    assert runs(conn)[1]["message"] == "some rows, one error; error: one tile failed"


def test_logged_run_records_an_exception_and_raises_it_again(conn):
    with pytest.raises(RuntimeError, match="boom"):
        with logged_run(conn, "nrcan_mrdem30", "x"):
            raise RuntimeError("boom")
    (r,) = runs(conn)
    assert r["status"] == "failed" and "RuntimeError: boom" in r["message"]
    assert r["started_utc"] <= r["finished_utc"]


# ------------------------------------------------------------ collector runs


def test_collect_writes_exactly_one_ok_row(loaded, raw_dir):
    api = FakeOpenMeteo()
    col.discover_cells(loaded, api, raw_dir, sleep=NO_SLEEP)
    report = col.collect_latest(loaded, api, raw_dir, now=NOW, sleep=NO_SLEEP)
    (r,) = runs(loaded)
    assert r["source_id"] == "open_meteo_hrdps" and r["status"] == "ok"
    assert r["rows_written"] == report.rows_written > 0
    # Second call: run already stored, still exactly one more row.
    col.collect_latest(loaded, api, raw_dir, now=NOW, sleep=NO_SLEEP)
    assert [x["status"] for x in runs(loaded)] == ["ok", "ok"]
    assert runs(loaded)[1]["rows_written"] == 0


def test_collect_writes_one_failed_row_when_fetch_raises(loaded, raw_dir):
    col.discover_cells(loaded, FakeOpenMeteo(), raw_dir, sleep=NO_SLEEP)

    def broken(url, params):
        raise ConnectionError("network down")

    with pytest.raises(om.OpenMeteoError, match="network down"):  # the retry wrapper re-raises as OpenMeteoError
        col.collect_latest(loaded, broken, raw_dir, now=NOW, sleep=NO_SLEEP)
    (r,) = runs(loaded)
    assert r["status"] == "failed" and r["rows_written"] == 0
    assert "network down" in r["message"]


def test_collect_with_no_run_available_is_failed(loaded, raw_dir):
    col.discover_cells(loaded, FakeOpenMeteo(), raw_dir, sleep=NO_SLEEP)
    recent = [om.utc_iso(r)[:16] for r in col.latest_runs(NOW)]
    api = FakeOpenMeteo(unavailable_runs=recent)
    col.collect_latest(loaded, api, raw_dir, now=NOW, sleep=NO_SLEEP)
    (r,) = runs(loaded)
    assert r["status"] == "failed" and "no recent run was available" in r["message"]


def test_backfill_rate_limited_midway_is_partial(loaded, raw_dir):
    col.discover_cells(loaded, FakeOpenMeteo(), raw_dir, sleep=NO_SLEEP)
    api = FakeOpenMeteo(rate_limit_after=3)  # stitched + 2 runs succeed, then 429
    report = col.backfill(loaded, api, date(2026, 10, 14), date(2026, 10, 16), raw_dir=raw_dir, sleep=NO_SLEEP)
    assert report.errors
    (r,) = runs(loaded)
    assert r["status"] == "partial" and r["rows_written"] == report.rows_written > 0
    assert "weather backfill 2026-10-14..2026-10-16" in r["message"]


def test_backfill_rate_limited_at_once_is_failed_and_raised(loaded, raw_dir):
    col.discover_cells(loaded, FakeOpenMeteo(), raw_dir, sleep=NO_SLEEP)
    api = FakeOpenMeteo(rate_limit_after=0)
    with pytest.raises(om.RateLimited):
        col.backfill(loaded, api, date(2026, 10, 14), date(2026, 10, 16), raw_dir=raw_dir, sleep=NO_SLEEP)
    (r,) = runs(loaded)
    assert r["status"] == "failed"


# ------------------------------------------------------------ quality flags


def test_range_flag_limits_and_boundaries():
    assert range_flag({}) is None
    assert range_flag({"wind_speed_10m_kmh": None}) is None
    ok = {"wind_speed_10m_kmh": 250.0, "temperature_2m_c": -60.0, "snowfall_cm": 0.0, "wind_direction_10m_deg": 360.0}
    assert range_flag(ok) is None
    for col_name, bad in [
        ("wind_speed_10m_kmh", -0.1), ("wind_speed_10m_kmh", 250.1), ("wind_gusts_10m_kmh", 300.0),
        ("wind_speed_700hpa_kmh", -1.0), ("temperature_2m_c", 40.5), ("temperature_700hpa_c", -61.0),
        ("snowfall_cm", -0.2), ("wind_direction_10m_deg", 361.0), ("wind_direction_700hpa_deg", -1.0),
    ]:
        flag = range_flag({col_name: bad})
        assert flag is not None and col_name in flag
    assert set(LIMITS) <= {c for _, c in om.VARIABLES.values()}


class BadValues(FakeOpenMeteo):
    """The fake API, with four impossible values in hours 0 to 3 of every location."""

    def __call__(self, url, params):
        status, body = super().__call__(url, params)
        if status != 200:
            return status, body
        body = copy.deepcopy(body)
        for loc in body if isinstance(body, list) else [body]:
            h = loc["hourly"]
            if "wind_speed_10m" in h:
                h["wind_speed_10m"][0] = -5.0
                h["temperature_2m"][1] = 55.0
                h["wind_direction_10m"][2] = 400.0
                h["snowfall"][3] = -1.0
        return status, body


def test_out_of_range_values_are_stored_flagged_and_counted(loaded, raw_dir):
    col.discover_cells(loaded, FakeOpenMeteo(), raw_dir, sleep=NO_SLEEP)
    n_cells = len(col.cells_for(loaded))
    run = datetime(2026, 10, 15, 12, tzinfo=UTC)
    report = col.fetch_single_run(loaded, BadValues(), col.cells_for(loaded), run, raw_dir, sleep=NO_SLEEP)
    assert loaded.execute("SELECT COUNT(*) FROM forecast_snapshots").fetchone()[0] == n_cells * 48  # nothing dropped
    flagged = loaded.execute(
        "SELECT valid_time_utc, quality_flag, wind_speed_10m_kmh, temperature_2m_c FROM forecast_snapshots "
        "WHERE quality_flag IS NOT NULL ORDER BY valid_time_utc"
    ).fetchall()
    assert len(flagged) == report.rows_flagged == n_cells * 4
    assert {r["valid_time_utc"] for r in flagged} == {
        "2026-10-15T12:00:00Z", "2026-10-15T13:00:00Z", "2026-10-15T14:00:00Z", "2026-10-15T15:00:00Z"
    }
    first = [r for r in flagged if r["valid_time_utc"] == "2026-10-15T12:00:00Z"][0]
    assert "wind_speed_10m_kmh" in first["quality_flag"] and first["wind_speed_10m_kmh"] == -5.0  # value kept
    second = [r for r in flagged if r["valid_time_utc"] == "2026-10-15T13:00:00Z"][0]
    assert "temperature_2m_c" in second["quality_flag"] and second["temperature_2m_c"] == 55.0
    # Status counts them per route.
    rows = {r.route_id: r for r in coverage(loaded, NOW)}
    total = sum(r.flagged_rows for r in rows.values())
    assert total >= n_cells * 4 and all(r.flagged_rows % 4 == 0 for r in rows.values())
    assert "qflag" in render_table(list(rows.values()), NOW)


def test_refetch_with_good_values_clears_the_flag(loaded, raw_dir):
    col.discover_cells(loaded, FakeOpenMeteo(), raw_dir, sleep=NO_SLEEP)
    run = datetime(2026, 10, 15, 12, tzinfo=UTC)
    col.fetch_single_run(loaded, BadValues(), col.cells_for(loaded), run, raw_dir, sleep=NO_SLEEP)
    col.fetch_single_run(loaded, FakeOpenMeteo(), col.cells_for(loaded), run, raw_dir, sleep=NO_SLEEP)
    assert loaded.execute("SELECT COUNT(*) FROM forecast_snapshots WHERE quality_flag IS NOT NULL").fetchone()[0] == 0


# ------------------------------------------------------------ status


def test_status_shows_last_run_per_source(loaded, raw_dir, tmp_path, capsys):
    api = FakeOpenMeteo()
    col.discover_cells(loaded, api, raw_dir, sleep=NO_SLEEP)
    col.collect_latest(loaded, api, raw_dir, now=NOW, sleep=NO_SLEEP)
    summary = {s["source_id"]: s for s in sources_summary(loaded)}
    assert set(summary) == SEEDED
    assert summary["open_meteo_hrdps"]["last_status"] == "ok" and summary["open_meteo_hrdps"]["runs"] == 1
    assert summary["avcan_min"]["last_run_utc"] is None
    text = render_table(coverage(loaded, NOW), NOW, sources_summary(loaded))
    assert "sources (last run)" in text
    assert "avcan_min           never run" in text
    line = next(x for x in text.splitlines() if x.strip().startswith("open_meteo_hrdps"))
    assert " ok " in line and "runs 1" in line


def test_cli_status_prints_sources(tmp_path, capsys):
    assert cli.main(["--db", str(tmp_path / "s.sqlite"), "status"]) == 0
    out = capsys.readouterr().out
    assert "sources (last run)" in out
    for source_id in SEEDED:
        assert source_id in out


class SingleRunsDown(FakeOpenMeteo):
    """The fake API whose single-runs endpoint times out, like Open-Meteo on 2026-12-17."""

    def __call__(self, url, params):
        if url == om.SINGLE_RUNS_URL:
            raise TimeoutError("Read timed out. (read timeout=60.0)")
        return super().__call__(url, params)


def test_crash_after_rows_were_written_is_partial_with_their_count(loaded, raw_dir):
    # Regression: this run used to be logged as "failed, 0 rows" although the
    # stitched archive rows were already stored.
    col.discover_cells(loaded, FakeOpenMeteo(), raw_dir, sleep=NO_SLEEP)
    with pytest.raises(om.OpenMeteoError, match="timed out"):
        col.backfill(loaded, SingleRunsDown(), date(2026, 10, 14), date(2026, 10, 16), raw_dir=raw_dir, sleep=NO_SLEEP)
    stored = loaded.execute("SELECT COUNT(*) FROM forecast_snapshots").fetchone()[0]
    assert stored > 0
    (r,) = runs(loaded)
    assert r["status"] == "partial"
    assert r["rows_written"] == stored
    assert "timed out" in r["message"]


def test_tracked_report_is_counted_once(conn):
    report = col.Report(rows_written=7)
    with logged_run(conn, "nrcan_mrdem30") as run:
        run.track(report)
        run.track(report)
    assert runs(conn)[0]["rows_written"] == 7
