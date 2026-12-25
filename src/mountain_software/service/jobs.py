"""What the service runs, how often, and the least each source should bring.

Each job is one ``mountain`` command. ``lane`` is the website (or the graphics card) it uses: two
jobs in one lane never run at the same time, so a website never gets two visitors from us.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

WINTER = (11, 12, 1, 2, 3, 4)
HRDPS = "gem_hrdps_continental"


@dataclass(frozen=True)
class Freshness:
    """``sql`` gives the newest UTC time stored; older than ``max_age_h`` means the source has gone quiet."""

    sql: str
    max_age_h: float
    months: tuple[int, ...] | None = None  # only judged in these months


@dataclass(frozen=True)
class Job:
    name: str
    title: str
    args: tuple[str, ...]
    calm_h: float
    storm_h: float
    lane: str
    timeout_min: float
    fresh: Freshness | None = None
    then: tuple[str, ...] = ()  # jobs to bring forward after this one succeeds


JOBS: tuple[Job, ...] = (
    Job("weather", "HRDPS at the peaks (Open-Meteo)", ("weather", "collect"), 3, 3, "open-meteo", 20,
        Freshness(f"SELECT MAX(issue_time_utc) FROM forecast_snapshots WHERE model = '{HRDPS}'", 18), ("publish",)),
    Job("summit-models", "Four models at summit height (Open-Meteo)", ("weather", "summit-models"), 6, 6, "open-meteo", 20,
        Freshness("SELECT MAX(finished_utc) FROM source_runs WHERE source_id = 'open_meteo_multimodel' AND rows_written > 0", 18)),
    Job("avcan-forecasts", "Avalanche Canada forecasts", ("avcan", "forecasts"), 6, 3, "avalanche.ca", 15,
        Freshness("SELECT MAX(date_issued_utc) FROM avcan_forecasts", 48, WINTER)),
    Job("min", "MIN reports", ("avcan", "min", "--since", "{day-7}"), 3, 1, "avalanche.ca", 15,
        Freshness("SELECT MAX(observed_utc) FROM min_submissions", 24 * 7, (12, 1, 2, 3)), ("labels",)),
    Job("labels", "Label candidates from MIN reports", ("labels", "propose"), 24, 24, "database", 15),
    Job("stations", "Ridge-top stations", ("stations", "collect"), 1, 1, "avalanche.ca", 10,
        Freshness("SELECT MAX(valid_time_utc) FROM station_obs", 24)),
    Job("mcr", "ACMG Mountain Conditions Report", ("web", "crawl", "--source", "web_mcr", "--history", "20"), 24, 6, "mountainconditions.ca", 40,
        Freshness("SELECT MAX(published_date) || 'T00:00:00Z' FROM web_reports WHERE source_id = 'web_mcr'", 24 * 21, WINTER)),
    Job("explor8ion", "Explor8ion trip reports", ("web", "crawl", "--source", "web_explor8ion", "--history", "20"), 24, 24, "explor8ion.com", 40),
    Job("hrdps-grid", "HRDPS over the whole Rockies (ECCC)", ("hrdps", "collect"), 0.5, 0.5, "weather.gc.ca", 60,
        Freshness("SELECT MAX(issue_time_utc) FROM hrdps_grids", 18)),
    Job("satellite", "Sentinel-2 snow maps", ("satellite", "collect"), 24, 24, "sentinel-2", 120,
        Freshness("SELECT MAX(acquired_utc) FROM satellite_scenes", 24 * 10)),
    Job("local-ai", "Local model reads allowed reports", ("extract", "llm", "--limit", "200"), 6, 6, "gpu", 180),
    Job("captures", "Posts saved with the browser button", ("capture", "import"), 1 / 6, 1 / 6, "captures", 5),
    Job("publish", "Score every peak and rebuild the website", ("service", "publish"), 6, 6, "publish", 30),
    Job("backup", "Database copy on the other drive", ("service", "backup"), 24, 24, "database", 30),
)

BACKOFF_MIN = (1, 5, 30, 360)


def command(job: Job, now: datetime) -> list[str]:
    day = (now - timedelta(days=7)).date().isoformat()
    return [a.replace("{day-7}", day) for a in job.args]


def next_due(job: Job, now: datetime, ok: bool, failures: int, storm: bool) -> datetime:
    """After a run that ended at ``now``. Failures wait 1, 5, 30 minutes, then 6 h, never longer than the normal rhythm."""
    usual = timedelta(hours=job.storm_h if storm else job.calm_h)
    if ok:
        return now + usual
    wait = timedelta(minutes=BACKOFF_MIN[min(max(failures, 1), len(BACKOFF_MIN)) - 1])
    return now + min(wait, usual)


@dataclass(frozen=True)
class Health:
    job: str
    title: str
    newest_utc: str | None
    age_h: float | None
    quiet: bool
    why: str


def _parse(s: str) -> datetime:
    t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def health(conn: sqlite3.Connection, now: datetime, jobs: tuple[Job, ...] = JOBS) -> list[Health]:
    """Whether each source still brings new data, whatever its last run said (the lesson of D89)."""
    out = []
    for j in jobs:
        if j.fresh is None:
            continue
        newest = conn.execute(j.fresh.sql).fetchone()[0]
        if newest is None:
            out.append(Health(j.name, j.title, None, None, True, "nothing stored yet"))
            continue
        age = (now - _parse(newest)).total_seconds() / 3600
        judged = j.fresh.months is None or now.month in j.fresh.months
        quiet = judged and age > j.fresh.max_age_h
        limit = f"{j.fresh.max_age_h:.0f} h" if j.fresh.max_age_h < 72 else f"{j.fresh.max_age_h / 24:.0f} days"
        why = f"newest is older than {limit}" if quiet else ("ok" if judged else "ok, outside its season")
        out.append(Health(j.name, j.title, newest, age, quiet, why))
    return out


def job_states(conn: sqlite3.Connection) -> list[dict]:
    """What the service wrote down about each job, soonest first."""
    return [dict(r) for r in conn.execute("SELECT * FROM service_jobs ORDER BY next_due_utc")]
