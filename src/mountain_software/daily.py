"""``mountain daily``: run every collector once, in order, each one guarded.

Analogy: a hut warden's morning round. Check the weather station, then the
avalanche bulletin, then the logbook. If the station is down, note it and go
on to the bulletin; one broken thing never stops the rest of the round.

Each step writes exactly one ``source_runs`` row (ok, partial or failed).
The exit code is 0 only when every step that ran was ``ok``.

Nothing here schedules anything. ``scripts/daily.ps1`` (Windows Task
Scheduler) and the systemd timer in ``docs/minipc-setup.md`` call this
command; both are off until McKinley turns them on.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .health.sources import RunLog, logged_run

# A step gets the open database and its RunLog, and returns a collector-style
# report (rows_written, errors, notes), or None. A step that fills a report
# while it works should ``run.track`` it first, so rows written before a crash
# are still counted.
StepFn = Callable[[sqlite3.Connection, RunLog], Any]


@dataclass(frozen=True)
class Step:
    name: str
    source_id: str
    run: StepFn | None  # None: not built yet, listed so the round shows what is coming
    detail: str = ""


@dataclass
class StepResult:
    name: str
    source_id: str
    status: str  # ok, partial, failed, or "not built"
    rows_written: int = 0
    message: str = ""


@dataclass
class DailyResult:
    steps: list[StepResult] = field(default_factory=list)

    @property
    def exit_code(self) -> int:
        return 0 if all(s.status in ("ok", "not built") for s in self.steps) else 1


def weather_step(fetch: Callable | None = None, raw_dir: Path = Path("data/raw")) -> StepFn:
    """Find cells for any new route or peak points (no calls when none are new), then store the newest run."""

    def run(conn: sqlite3.Connection, log: RunLog):
        from .weather import collector, openmeteo

        f = fetch or openmeteo.http_fetcher()
        log.track(collector.discover_cells(conn, f, raw_dir))
        collector.collect_latest(conn, f, raw_dir, log_run=False, report=log.track(collector.Report()))
        return None

    return run


def avcan_step(fetch: Callable | None = None, raw_dir: Path = Path("data/raw/avcan")) -> StepFn:
    """Store forecast areas and the current official forecasts, and map peaks to areas."""

    def run(conn: sqlite3.Connection, log: RunLog):
        from .avcan import forecasts
        from .avcan.client import http_fetch

        forecasts.collect(conn, fetch or http_fetch, raw_dir, report=log.track(forecasts.Report()), log_run=False)
        return None

    return run


MIN_LOOKBACK_DAYS = 7


def min_step(fetch: Callable | None = None, raw_dir: Path = Path("data/raw/min")) -> StepFn:
    """MIN reports observed in the last 7 days (reports are often posted a few days late)."""

    def run(conn: sqlite3.Connection, log: RunLog):
        from datetime import UTC, datetime, timedelta

        from .avcan import min as mn
        from .avcan.client import http_fetch

        today = datetime.now(UTC).date()
        mn.collect(conn, fetch or http_fetch, today - timedelta(days=MIN_LOOKBACK_DAYS), today, raw_dir,
                   report=log.track(mn.Report()), log_run=False)
        return None

    return run


def stations_step(
    fetch_json: Callable | None = None, raw_dir: Path = Path("data/raw"), sleep: Callable | None = None
) -> StepFn:
    """The last 7 days of hourly measurements from the chosen ridge-top stations."""

    def run(conn: sqlite3.Connection, log: RunLog):
        from .validation import stations as st

        st.collect(conn, fetch_json, raw_dir=raw_dir, sleep=sleep, report=log.track(st.Report()), log_run=False)
        return None

    return run


def summit_models_step(fetch: Callable | None = None, raw_dir: Path = Path("data/raw")) -> StepFn:
    """ECMWF, GFS, ICON and GEM on pressure levels at every summit (P6-07a)."""

    def run(conn: sqlite3.Connection, log: RunLog):
        from .weather import multimodel as mm

        mm.collect(conn, fetch, raw_dir=raw_dir, report=log.track(mm.Report()))
        return None

    return run


def default_steps(
    fetch: Callable | None = None,
    raw_dir: Path = Path("data/raw"),
    avcan_fetch: Callable | None = None,
    stations_fetch: Callable | None = None,
    sleep: Callable | None = None,
    multimodel_fetch: Callable | None = None,
) -> list[Step]:
    """The round, in order. Later phases replace the ``None`` runs with real collectors."""
    return [
        Step("weather", "open_meteo_hrdps", weather_step(fetch, raw_dir),
             "cell discovery for new points, then the newest HRDPS run for every cell"),
        Step("avalanche forecasts", "avcan_forecasts", avcan_step(avcan_fetch, raw_dir / "avcan"),
             "official forecast areas and current forecasts (links and times only); map peaks to areas"),
        Step("MIN reports", "avcan_min", min_step(avcan_fetch, raw_dir / "min"),
             f"Mountain Information Network reports observed in the last {MIN_LOOKBACK_DAYS} days, inside our regions"),
        Step("ridge-top stations", "avcan_stations", stations_step(stations_fetch, raw_dir, sleep),
             "last 7 days of hourly wind and temperature from the chosen ridge-top stations"),
        Step("summit models", "open_meteo_multimodel", summit_models_step(multimodel_fetch, raw_dir),
             "ECMWF, GFS, ICON and GEM on pressure levels at every summit, 3 days ahead"),
    ]


def run_daily(conn: sqlite3.Connection, steps: list[Step], log: Callable[[str], None] = print,
              *, checkpoint: Callable[[], None] = lambda: None) -> DailyResult:
    """Run each built step once. A step that raises is recorded as failed and the round goes on."""
    result = DailyResult()
    for step in steps:
        checkpoint()
        if step.run is None:
            log(f"-- {step.name}: not built yet ({step.detail})")
            result.steps.append(StepResult(step.name, step.source_id, "not built", message=step.detail))
            continue
        log(f"-- {step.name} ({step.source_id})")
        run = None
        try:
            with logged_run(conn, step.source_id, f"daily: {step.name}") as run:
                report = step.run(conn, run)
                if report is not None:
                    run.track(report)
            status = run.status
        except Exception as exc:  # guarded: one failing source never stops the others
            # partial when the step had stored rows before it failed (see RunLog.track)
            status = run.status if run is not None else "failed"
            if run is None:
                log(f"   could not start: {exc}")
        msg = run.message() if run is not None else ""
        rows = run.rows_written if run is not None else 0
        log(f"   {status}, rows written {rows}" + (f": {msg}" if msg and status != "ok" else ""))
        result.steps.append(StepResult(step.name, step.source_id, status, rows, msg))
    return result


def describe(steps: list[Step]) -> str:
    """The plan for ``--dry-run``: what would run, without running it."""
    lines = ["mountain daily would run, in order (dry run: no network, nothing written):"]
    for i, step in enumerate(steps, 1):
        state = "runs" if step.run is not None else "not built yet"
        lines.append(f"  {i}. {step.name} [{step.source_id}] {state}: {step.detail}")
    lines.append("Each step that runs writes one source_runs row. Exit code 0 only when every step is ok.")
    return "\n".join(lines)
