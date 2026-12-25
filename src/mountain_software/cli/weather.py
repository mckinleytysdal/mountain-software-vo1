"""Commands that collect weather: forecasts, wind stations and satellite snow."""

from __future__ import annotations

import argparse
from datetime import UTC, date, datetime
from pathlib import Path

from .. import db
from ..routes import DEFAULT_MANIFEST, load_manifest


def _print_report(label: str, report) -> None:
    print(f"== {label}")
    print(f"   requests {report.requests}, rows written {report.rows_written}, new cells {report.cells_found}")
    if report.rows_flagged:
        print(f"   rows flagged out of range (kept, see quality_flag): {report.rows_flagged}")
    if report.runs_fetched:
        print(f"   runs fetched: {len(report.runs_fetched)} ({report.runs_fetched[0]} .. {report.runs_fetched[-1]})")
    if report.runs_skipped_existing:
        print(f"   runs already stored (skipped): {len(report.runs_skipped_existing)}")
    if report.runs_unavailable:
        print(f"   runs not available: {', '.join(report.runs_unavailable)}")
    for note in report.notes:
        print(f"   note: {note}")
    for err in report.errors:
        print(f"   ERROR: {err}")


def cmd_weather_cells(args: argparse.Namespace) -> int:
    from ..weather import collector, openmeteo

    conn = db.connect(args.db)
    report = collector.discover_cells(conn, openmeteo.http_fetcher(), Path(args.raw_dir))
    _print_report("cell discovery", report)
    for region, n in sorted(collector.cell_counts_by_region(conn).items()):
        print(f"   {region}: {n} unique HRDPS cells")
    return 0


def cmd_weather_collect(args: argparse.Namespace) -> int:
    from ..weather import collector, openmeteo

    conn = db.connect(args.db)
    report = collector.collect_latest(conn, openmeteo.http_fetcher(), Path(args.raw_dir), region_ids=args.region)
    _print_report("collect latest run", report)
    return 1 if report.errors else 0


def cmd_weather_backfill(args: argparse.Namespace) -> int:
    from ..weather import collector, openmeteo

    conn = db.connect(args.db)
    fetch = openmeteo.http_fetcher()
    run_hours = tuple(int(h) for h in args.run_hours.split(",")) if args.run_hours else ()
    if args.start:
        start = date.fromisoformat(args.start)
        end = date.fromisoformat(args.end or args.start)
        jobs = [collector.BackfillJob(f"{args.region or 'all'} {start}..{end}", args.region, start, end)]
    else:
        today = datetime.now(UTC).date()
        jobs = collector.plan_backfill(load_manifest(Path(args.manifest)), today)
    failed = False
    for job in jobs:
        if hasattr(args, "batch_check"):
            args.batch_check()
        report = collector.backfill(
            conn,
            fetch,
            job.start,
            job.end,
            region_ids=[job.region_id] if job.region_id else None,
            raw_dir=Path(args.raw_dir),
            run_hours=run_hours,
            include_runs=bool(run_hours),
            runs_from=job.runs_from,
        )
        _print_report(job.label, report)
        failed = failed or bool(report.errors)
    return 1 if failed else 0


def cmd_weather_summit_models(args: argparse.Namespace) -> int:
    from ..health.sources import logged_run
    from ..weather import multimodel as mm

    conn = db.connect(args.db)
    with logged_run(conn, mm.SOURCE_ID, "summit models") as run:
        rep = run.track(mm.Report())
        mm.collect(conn, mm.http_fetcher(), raw_dir=Path(args.raw_dir), peak_ids=args.peak or None, report=rep)
    for line in rep.notes + rep.errors:
        print(line)
    return 0 if not rep.errors else 1


def cmd_weather_summit(args: argparse.Namespace) -> int:
    from ..weather import multimodel as mm

    conn = db.connect(args.db)
    start = datetime.strptime(args.start, "%Y-%m-%dT%H:%MZ").replace(tzinfo=UTC) if args.start else None
    hours, meta = mm.table(conn, args.peak, elev_m=args.elev, start=start, hours=args.hours)
    print(mm.format_table(hours, meta, every=args.every))
    return 0


def cmd_hrdps_collect(args: argparse.Namespace) -> int:
    from ..health.sources import logged_run
    from ..weather import hrdps_grid as hg

    conn = db.connect(args.db)
    with logged_run(conn, hg.SOURCE_ID, "hrdps collect") as run:
        report = run.track(hg.Report())
        if args.run:
            issue = datetime.strptime(args.run, "%Y%m%dT%H").replace(tzinfo=UTC)
            hg.fetch_run(conn, issue, range(args.leads + 1), report=report)
        else:
            hg.collect(conn, report=report, max_minutes=args.minutes)
    for line in report.errors[:10] + report.notes:
        print(line)
    print(f"{report.rows_written} new hours stored; {hg.summary(conn)}")
    return 1 if report.errors else 0


def cmd_hrdps_status(args: argparse.Namespace) -> int:
    from ..weather import hrdps_grid as hg

    print(hg.summary(db.connect(args.db)))
    return 0


def cmd_satellite_collect(args: argparse.Namespace) -> int:
    from datetime import time

    from ..health.sources import logged_run
    from ..satellite import sentinel

    conn = db.connect(args.db)
    now = datetime.combine(date.fromisoformat(args.until), time(23, 59, 59), UTC) if args.until else None
    with logged_run(conn, "sentinel2_l2a", "satellite collect") as run:
        report = run.track(sentinel.Report())
        sentinel.collect(conn, days=args.days, now=now, peaks=args.peak, report=report)
    for line in report.errors[:10] + report.notes:
        print(line)
    print(f"{report.rows_written} new scenes, {report.requests} requests, {len(report.errors)} errors")
    return 1 if report.errors else 0


def cmd_stations_collect(args: argparse.Namespace) -> int:
    from ..validation import stations as st

    conn = db.connect(args.db)
    report = st.collect(conn, days=args.days, raw_dir=Path(args.raw_dir))
    print(f"== stations: {report.stations} of {len(st.STATIONS)} collected, {report.rows_written} hourly rows upserted"
          f" (last {args.days} days)")
    for s in st.freshness(conn, datetime.now(UTC)):
        print(f"   {s['station_id']:>4d}  {s['name']:16s} newest {s['newest_utc'] or '-'}")
    for e in report.errors:
        print(f"   error: {e}")
    return 0 if not report.errors else 1


def add_commands(sub) -> None:
    weather = sub.add_parser("weather", help="weather cells, collection and backfill").add_subparsers(
        dest="action", required=True
    )
    for name, func, text in (
        ("cells", cmd_weather_cells, "find the HRDPS grid cell of every route point and peak point"),
        ("collect", cmd_weather_collect, "store the newest model run for every cell (the future daily job)"),
        ("backfill", cmd_weather_backfill, "fill past dates from the archive"),
    ):
        p = weather.add_parser(name, help=text)
        p.add_argument("--raw-dir", default="data/raw")
        p.set_defaults(func=func)
        if name == "collect":
            p.add_argument("--region", action="append", help="limit to a region (repeatable)")
        if name == "backfill":
            p.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
            p.add_argument("--region", help="region_id (with --start)")
            p.add_argument("--start", help="first day YYYY-MM-DD; without it the manifest plan is used")
            p.add_argument("--end", help="last day YYYY-MM-DD (default: --start)")
            p.add_argument(
                "--run-hours",
                default="0,12",
                help="UTC run hours to fetch as true forecasts, e.g. 0,6,12,18; empty string for stitched only",
            )

    smm = weather.add_parser("summit-models", help="ECMWF, GFS, ICON and GEM on pressure levels at every summit")
    smm.add_argument("--peak", action="append", help="only this peak (repeatable)")
    smm.add_argument("--raw-dir", default="data/raw")
    smm.set_defaults(func=cmd_weather_summit_models)
    sm = weather.add_parser("summit", help="the four models at summit height (or --elev), side by side, next hours")
    sm.add_argument("--peak", required=True)
    sm.add_argument("--elev", type=float, help="height in m (default: the peak's stored summit height)")
    sm.add_argument("--hours", type=int, default=48)
    sm.add_argument("--every", type=int, default=3, help="print every Nth hour")
    sm.add_argument("--start", help="UTC start, e.g. 2026-12-19T00:00Z (default: this hour)")
    sm.set_defaults(func=cmd_weather_summit)

    hr = sub.add_parser("hrdps", help="Canada's 2.5 km model over the whole Rockies, from ECCC").add_subparsers(
        dest="action", required=True)
    hc = hr.add_parser("collect", help="download what ECCC has announced since the last time")
    hc.add_argument("--minutes", type=float, default=45, help="stop after this long (default: %(default)s)")
    hc.add_argument("--run", help="instead: one run by address, YYYYMMDDTHH, for a test or a gap")
    hc.add_argument("--leads", type=int, default=48, help="with --run: hours ahead (default: %(default)s)")
    hc.set_defaults(func=cmd_hrdps_collect)
    hr.add_parser("status", help="how much is stored").set_defaults(func=cmd_hrdps_status)

    sat = sub.add_parser("satellite", help="snow and bare ground from Sentinel-2 images").add_subparsers(
        dest="action", required=True)
    sc2 = sat.add_parser("collect", help="new images of every peak")
    sc2.add_argument("--days", type=int, default=10, help="look this far back (default: %(default)s)")
    sc2.add_argument("--until", help="last day YYYY-MM-DD (default: today)")
    sc2.add_argument("--peak", action="append", help="only this peak; repeat for more")
    sc2.set_defaults(func=cmd_satellite_collect)

    stations = sub.add_parser("stations", help="Avalanche Canada ridge-top weather stations").add_subparsers(
        dest="action", required=True)
    sc = stations.add_parser("collect", help="upsert the last days of hourly measurements for the chosen stations")
    sc.add_argument("--days", type=int, default=7)
    sc.add_argument("--raw-dir", default="data/raw")
    sc.set_defaults(func=cmd_stations_collect)
