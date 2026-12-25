"""Commands that run the others: the always-on service and the one-shot daily run."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
from pathlib import Path

from .. import db
from .scoring import print_scored


def cmd_service_run(args: argparse.Namespace) -> int:
    from ..service import run

    try:
        run.run_forever(Path(args.db), minutes=args.minutes)
    except run.AlreadyRunning as exc:
        print(exc)
        return 3
    return 0


def cmd_service_status(args: argparse.Namespace) -> int:
    from ..service import autostart, jobs, run

    conn = db.connect(args.db)
    now = datetime.now(UTC)
    print(f"service: {'running' if run.is_running() else 'not running'}; starts with Windows: {autostart.describe()}")
    state = {r["job"]: r for r in conn.execute("SELECT * FROM service_jobs")}
    print(f"{'job':<16} {'last finished':<21} {'result':<9} {'next due':<21} message")
    for j in jobs.JOBS:
        r = state.get(j.name)
        if r is None:
            print(f"{j.name:<16} never run")
            continue
        result = "-" if r["last_exit"] is None else "ok" if r["last_exit"] == 0 else f"exit {r['last_exit']}"
        print(f"{j.name:<16} {r['last_finish_utc'] or '-':<21} {result:<9} {r['next_due_utc']:<21} {(r['last_message'] or '')[:90]}")
    quiet = [h for h in jobs.health(conn, now) if h.quiet]
    for h in quiet:
        print(f"QUIET  {h.title}: {h.why}" + (f" (newest {h.newest_utc})" if h.newest_utc else ""))
    print("every source is bringing new data" if not quiet else f"{len(quiet)} source(s) have gone quiet")
    return 1 if quiet else 0


def cmd_service_stop(args: argparse.Namespace) -> int:
    from ..service import run

    stopped = run.request_stop()
    print("stopped" if stopped else "asked to stop, but it is still running")
    return 0 if stopped else 1


def cmd_service_on(args: argparse.Namespace) -> int:
    from ..service import autostart

    print(autostart.on())
    return 0


def cmd_service_off(args: argparse.Namespace) -> int:
    from ..service import autostart, run

    print(autostart.off())
    return 0 if run.request_stop() else 1


def cmd_service_publish(args: argparse.Namespace) -> int:
    from ..service.publish import publish

    return 0 if publish(Path(args.db), Path(args.out)) else 1


def cmd_service_backup(args: argparse.Namespace) -> int:
    from ..service import run

    out = run.backup(Path(args.db))
    print(f"copied and checked: {out} ({out.stat().st_size / 1e6:.0f} MB)")
    return 0


def cmd_daily(args: argparse.Namespace) -> int:
    from ..daily import default_steps, describe, run_daily

    steps = default_steps(raw_dir=Path(args.raw_dir))
    if args.dry_run:
        print(describe(steps))
        return 0
    conn = db.connect(args.db)
    started = datetime.now(UTC)
    print(f"mountain daily started {started.strftime('%Y-%m-%dT%H:%M:%SZ')}")
    check = getattr(args, 'batch_check', lambda: None)
    result = run_daily(conn, steps, checkpoint=check)
    check()
    # Score every route and summit grid for now, so the app shows current results (P5-04, D73).
    # Scoring is not a data source, so it writes no source_runs row and does not change the exit code.
    from ..exposure import index as ex

    as_of, why = ex.default_as_of(conn)
    print(f"exposure as of {why}")
    print_scored(ex.score_all(conn, as_of), as_of)
    bad = [s.name for s in result.steps if s.status not in ("ok", "not built")]
    print("all steps ok" if not bad else f"steps not ok: {', '.join(bad)}")
    return result.exit_code


def add_commands(sub) -> None:
    serv = sub.add_parser("service", help="the always-on service (docs/always-on.md)").add_subparsers(dest="action", required=True)
    sr = serv.add_parser("run", help="keep every source fresh until stopped")
    sr.add_argument("--minutes", type=float, help="stop by itself after this long")
    sr.set_defaults(func=cmd_service_run)
    serv.add_parser("status", help="every job, and sources that have gone quiet").set_defaults(func=cmd_service_status)
    serv.add_parser("stop", help="end the running service").set_defaults(func=cmd_service_stop)
    serv.add_parser("on", help="start with Windows at log-in, hidden, and start now").set_defaults(func=cmd_service_on)
    serv.add_parser("off", help="stop, and no longer start with Windows").set_defaults(func=cmd_service_off)
    sp = serv.add_parser("publish", help="score every peak and swap in a new website")
    sp.add_argument("--out", default="data/processed/site")
    sp.set_defaults(func=cmd_service_publish)
    serv.add_parser("backup", help="copy the database to the backup folder, seven kept").set_defaults(func=cmd_service_backup)

    daily = sub.add_parser("daily", help="run every collector once, each guarded (for a scheduler; nothing is scheduled)")
    daily.add_argument("--dry-run", action="store_true", help="print the steps without running them")
    daily.add_argument("--raw-dir", default="data/raw")
    daily.set_defaults(func=cmd_daily)
