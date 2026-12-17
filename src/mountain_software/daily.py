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

from .health.sources import logged_run

# A step gets the open database and returns a collector-style report
# (rows_written, errors, notes), or None.
StepFn = Callable[[sqlite3.Connection], Any]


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

    def run(conn: sqlite3.Connection):
        from .weather import collector, openmeteo

        f = fetch or openmeteo.http_fetcher()
        report = collector.discover_cells(conn, f, raw_dir)
        latest = collector.collect_latest(conn, f, raw_dir, log_run=False)
        latest.rows_written += report.rows_written
        latest.notes = report.notes + latest.notes
        latest.errors = report.errors + latest.errors
        return latest

    return run


def default_steps(fetch: Callable | None = None, raw_dir: Path = Path("data/raw")) -> list[Step]:
    """The round, in order. Later phases replace the ``None`` runs with real collectors."""
    return [
        Step("weather", "open_meteo_hrdps", weather_step(fetch, raw_dir),
             "cell discovery for new points, then the newest HRDPS run for every cell"),
        Step("avalanche forecasts", "avcan_forecasts", None, "built in task P2-01"),
        Step("MIN reports", "avcan_min", None, "built in task P2-02"),
        Step("ridge-top stations", "avcan_stations", None, "built in task P2-03"),
    ]


def run_daily(conn: sqlite3.Connection, steps: list[Step], log: Callable[[str], None] = print) -> DailyResult:
    """Run each built step once. A step that raises is recorded as failed and the round goes on."""
    result = DailyResult()
    for step in steps:
        if step.run is None:
            log(f"-- {step.name}: not built yet ({step.detail})")
            result.steps.append(StepResult(step.name, step.source_id, "not built", message=step.detail))
            continue
        log(f"-- {step.name} ({step.source_id})")
        run = None
        try:
            with logged_run(conn, step.source_id, f"daily: {step.name}") as run:
                report = step.run(conn)
                if report is not None:
                    run.from_report(report)
            status = run.status
        except Exception as exc:  # guarded: one failing source never stops the others
            status = "failed"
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
