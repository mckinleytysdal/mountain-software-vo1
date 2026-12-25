"""P1-04: `mountain daily` runs every collector once, each guarded. No network."""

import re
from pathlib import Path
from types import SimpleNamespace

from fake_avcan import FakeAvcan, FakeStations
from fake_openmeteo import FakeOpenMeteo
from mountain_software import cli
from mountain_software import daily as dl
from test_weather_collector import loaded, raw_dir  # noqa: F401  (pytest fixtures)

ROOT = Path(__file__).resolve().parents[1]


def runs(conn):
    return [dict(r) for r in conn.execute("SELECT source_id, status, rows_written, message FROM source_runs ORDER BY run_id")]


def fake_step(name, source_id, calls, rows=3, errors=(), raises=None):
    def run(conn, log):
        calls.append(name)
        if raises:
            raise raises
        return SimpleNamespace(rows_written=rows, errors=list(errors), notes=[])

    return dl.Step(name, source_id, run, "fake")


def all_faked(raw, calls):
    weather = dl.default_steps(fetch=FakeOpenMeteo(), raw_dir=raw)[0]

    def counted(conn, log):
        calls.append("weather")
        return weather.run(conn, log)

    return [
        dl.Step("weather", "open_meteo_hrdps", counted, "fake API"),
        fake_step("avalanche forecasts", "avcan_forecasts", calls),
        fake_step("MIN reports", "avcan_min", calls),
        fake_step("ridge-top stations", "avcan_stations", calls),
    ]


def test_all_sources_faked_runs_every_step_and_exits_0(loaded, raw_dir):
    calls = []
    result = dl.run_daily(loaded, all_faked(raw_dir, calls), log=lambda s: None)
    assert calls == ["weather", "avalanche forecasts", "MIN reports", "ridge-top stations"]
    assert [s.status for s in result.steps] == ["ok"] * 4
    assert result.exit_code == 0
    got = runs(loaded)
    assert [r["source_id"] for r in got] == ["open_meteo_hrdps", "avcan_forecasts", "avcan_min", "avcan_stations"]
    assert all(r["status"] == "ok" for r in got)
    weather_rows = loaded.execute("SELECT COUNT(*) FROM forecast_snapshots").fetchone()[0]
    assert got[0]["rows_written"] == weather_rows > 0  # cells were discovered, then the newest run stored


def test_one_failing_source_does_not_stop_the_rest(loaded, raw_dir):
    calls = []
    steps = all_faked(raw_dir, calls)
    steps[1] = fake_step("avalanche forecasts", "avcan_forecasts", calls, raises=ConnectionError("api down"))
    result = dl.run_daily(loaded, steps, log=lambda s: None)
    assert calls == ["weather", "avalanche forecasts", "MIN reports", "ridge-top stations"]
    assert [s.status for s in result.steps] == ["ok", "failed", "ok", "ok"]
    assert result.exit_code == 1
    failed = [r for r in runs(loaded) if r["status"] == "failed"]
    assert len(failed) == 1 and "api down" in failed[0]["message"]
    assert len(runs(loaded)) == 4  # exactly one row per step


def test_partial_step_makes_exit_non_zero(conn):
    calls = []
    steps = [fake_step("MIN reports", "avcan_min", calls, rows=4, errors=["one page failed"])]
    result = dl.run_daily(conn, steps, log=lambda s: None)
    assert result.steps[0].status == "partial" and result.exit_code == 1
    assert runs(conn)[0]["status"] == "partial"


def test_weather_step_writes_one_run_row_not_two(loaded, raw_dir):
    steps = dl.default_steps(fetch=FakeOpenMeteo(), raw_dir=raw_dir)[:1]
    dl.run_daily(loaded, steps, log=lambda s: None)
    assert [r["source_id"] for r in runs(loaded)] == ["open_meteo_hrdps"]


def test_default_round_runs_all_five_steps_with_fakes(conn, tmp_path):
    steps = dl.default_steps(fetch=FakeOpenMeteo(), raw_dir=tmp_path, avcan_fetch=FakeAvcan(),
                             stations_fetch=FakeStations(), sleep=lambda s: None)
    assert [s.source_id for s in steps] == ["open_meteo_hrdps", "avcan_forecasts", "avcan_min", "avcan_stations",
                                            "open_meteo_multimodel"]
    lines = []
    result = dl.run_daily(conn, steps, log=lines.append)
    assert [s.status for s in result.steps] == ["ok", "ok", "ok", "ok", "ok"]  # no peaks: summit models has nothing to fetch
    assert (tmp_path / "avcan").is_dir()  # raw AvCan responses go under the daily raw folder
    assert result.exit_code == 0
    assert conn.execute("SELECT COUNT(DISTINCT station_id) FROM station_obs").fetchone()[0] == 3
    # No cells yet: the weather step is ok with a note, and still logged once.
    r = runs(conn)[0]
    assert r["source_id"] == "open_meteo_hrdps" and r["status"] == "ok" and "no weather cells yet" in r["message"]
    assert [x["source_id"] for x in runs(conn)] == ["open_meteo_hrdps", "avcan_forecasts", "avcan_min", "avcan_stations",
                                                    "open_meteo_multimodel"]


def test_dry_run_lists_steps_and_writes_nothing(tmp_path, capsys):
    db_path = tmp_path / "never.sqlite"
    assert cli.main(["--db", str(db_path), "daily", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "dry run" in out and "open_meteo_hrdps" in out and "avcan_min" in out
    assert not db_path.exists()


def test_cli_daily_exit_code_follows_the_steps(tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(
        dl, "default_steps",
        lambda raw_dir=None, fetch=None: [fake_step("a", "avcan_min", calls), fake_step("b", "avcan_forecasts", calls, raises=RuntimeError("x"))],
    )
    assert cli.main(["--db", str(tmp_path / "d.sqlite"), "daily"]) == 1
    assert calls == ["a", "b"]
    assert "steps not ok: b" in capsys.readouterr().out
    monkeypatch.setattr(dl, "default_steps", lambda raw_dir=None, fetch=None: [fake_step("a", "avcan_min", calls)])
    assert cli.main(["--db", str(tmp_path / "d.sqlite"), "daily"]) == 0


SCHEDULER_CALLS = re.compile(r"schtasks|Register-ScheduledTask|New-ScheduledTask|systemctl|crontab", re.IGNORECASE)


def test_only_the_approved_module_creates_a_schedule():
    """McKinley approved one: the service starting at log-in (D90, D91). Only `mountain service on` turns it on."""
    files = list((ROOT / "src").rglob("*.py")) + list((ROOT / "scripts").glob("*"))
    hits = [str(f.relative_to(ROOT)) for f in files if f.is_file() and SCHEDULER_CALLS.search(f.read_text(encoding="utf-8"))]
    assert [Path(h).as_posix() for h in hits] == ["src/mountain_software/service/autostart.py"]
    callers = [f.relative_to(ROOT).as_posix() for f in files if f.is_file() and "autostart.on(" in f.read_text(encoding="utf-8")]
    assert callers == ["src/mountain_software/cli/service.py"]


def test_daily_script_logs_to_the_ignored_folder():
    text = (ROOT / "scripts/daily.ps1").read_text(encoding="utf-8")
    assert "data\\logs" in text and "daily.log" in text
    assert "'mountain', 'daily'" in text
    assert "-DryRun" in text or "$DryRun" in text



def test_step_crash_keeps_rows_it_had_tracked(conn):
    # Regression: a step that stored rows and then crashed was logged as "failed, 0 rows".
    def half_done(conn, log):
        report = log.track(SimpleNamespace(rows_written=0, errors=[], notes=[]))
        report.rows_written = 12
        raise TimeoutError("read timed out")

    result = dl.run_daily(conn, [dl.Step("weather", "open_meteo_hrdps", half_done, "fake")], log=lambda s: None)
    (r,) = runs(conn)
    assert (r["status"], r["rows_written"]) == ("partial", 12)
    assert result.steps[0].status == "partial" and result.exit_code == 1


def test_a_step_without_code_is_listed_not_run(conn):
    lines = []
    result = dl.run_daily(conn, [dl.Step("future source", "avcan_min", None, "planned")], log=lines.append)
    assert result.steps[0].status == "not built" and result.exit_code == 0
    assert any("not built yet" in x for x in lines)
    assert runs(conn) == []
