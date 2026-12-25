"""Command line entry point: ``uv run mountain <command>``.

Each module here holds one group of commands. A ``cmd_...`` function reads the arguments, calls the
library and prints the result; the work itself is done in the packages next to this one.
"""

from __future__ import annotations

import argparse
import logging

from .. import db
from ..studio_batch import batch
from . import ground, pages, reports, scoring, service, weather

LOG_FORMAT = "%(levelname)s %(name)s: %(message)s"

# Long jobs that share this PC with other programs, and their fixed name in the queue (studio_batch.py).
QUEUED = {
    ("daily", None): "mountain-daily",
    ("extract", "llm"): "mountain-extract",
    ("weather", "backfill"): "mountain-backfill",
    ("terrain", "compute"): "mountain-terrain",
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mountain", description="Mountain Software research pipeline")
    parser.add_argument("--db", default=str(db.DEFAULT_DB_PATH), help="SQLite database path")
    parser.add_argument("-v", "--verbose", action="store_true", help="also log what the collectors are doing")
    sub = parser.add_subparsers(dest="command", required=True)
    for group in (ground, weather, reports, scoring, pages, service):
        group.add_commands(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    from ..weather.openmeteo import OpenMeteoError, RateLimited

    args = build_parser().parse_args(argv)
    from_console = argv is None  # not a test or another program calling us
    if from_console:
        # Results go to standard output, the log to standard error.
        logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format=LOG_FORMAT)
    job_name = QUEUED.get((args.command, getattr(args, "action", None)))
    try:
        if from_console and job_name and not getattr(args, "dry_run", False):
            with batch(job_name) as job:
                args.batch_check = lambda: job.check(force=True)
                code = args.func(args)
                job.failed = bool(code)
                return code
        return args.func(args)
    except RateLimited as exc:
        print(f"Open-Meteo refused the request (rate limit): {exc}")
        print("Nothing partial was lost: rerun the same command later and it continues where it stopped.")
        return 2
    except OpenMeteoError as exc:
        print(f"Open-Meteo error: {exc}")
        return 2
