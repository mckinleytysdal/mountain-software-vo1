"""Command line entry point: ``uv run mountain <command>``."""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, date, datetime
from pathlib import Path

from . import db
from .studio_batch import batch
from .routes import DEFAULT_MANIFEST, load_all, load_manifest


def cmd_routes_load(args: argparse.Namespace) -> int:
    conn = db.connect(args.db)
    result = load_all(conn, Path(args.manifest), force=args.force)
    for route_id, p in result.loaded.items():
        print(
            f"{route_id:26s} raw {p.distance_raw_m / 1000:6.2f} km  used {p.distance_m / 1000:6.2f} km  "
            f"+{p.gain_gpx_m:5.0f} m (GPX)  max {p.max_ele_gpx_m or float('nan'):5.0f} m  "
            f"points clean {len(p.clean):5d} used {len(p.used):5d}  route points {len(p.route_points):4d}"
            f"{'  (thinned to ~10 s)' if p.thinned else ''}"
        )
    for route_id in result.unchanged:
        print(f"{route_id:26s} unchanged (same file and method); use --force to reload")
    for route_id, path in result.missing.items():
        print(f"{route_id:26s} skipped: file not found at {path}")
    for peak_id, n in result.peak_points.items():
        print(f"{peak_id:26s} summit grid " + (f"{n} peak points" if n is not None else "unchanged"))
    return 0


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
    from .weather import collector, openmeteo

    conn = db.connect(args.db)
    report = collector.discover_cells(conn, openmeteo.http_fetcher(), Path(args.raw_dir))
    _print_report("cell discovery", report)
    for region, n in sorted(collector.cell_counts_by_region(conn).items()):
        print(f"   {region}: {n} unique HRDPS cells")
    return 0


def cmd_weather_collect(args: argparse.Namespace) -> int:
    from .weather import collector, openmeteo

    conn = db.connect(args.db)
    report = collector.collect_latest(conn, openmeteo.http_fetcher(), Path(args.raw_dir), region_ids=args.region)
    _print_report("collect latest run", report)
    return 1 if report.errors else 0


def cmd_weather_backfill(args: argparse.Namespace) -> int:
    from .weather import collector, openmeteo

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


def cmd_terrain_compute(args: argparse.Namespace) -> int:
    from .terrain.pipeline import peak_terrain, route_terrain

    conn = db.connect(args.db)
    named = bool(args.route or args.peak)
    route_ids = args.route or ([] if named else [r[0] for r in conn.execute("SELECT route_id FROM routes ORDER BY route_id")])
    peak_ids = args.peak or ([] if named else [r[0] for r in conn.execute("SELECT DISTINCT peak_id FROM peak_points ORDER BY peak_id")])
    for peak_id in peak_ids:
        if hasattr(args, "batch_check"):
            args.batch_check()
        summary = peak_terrain(conn, peak_id)
        print(
            f"{peak_id} (summit grid): {summary['points']} peak points, DEM window {summary['dem_shape']}, "
            f"{summary['points_outside_dem']} outside DEM"
        )
    for route_id in route_ids:
        if hasattr(args, "batch_check"):
            args.batch_check()
        summary = route_terrain(conn, route_id)
        print(
            f"{route_id}: {summary['points']} route points, DEM window {summary['dem_shape']}, "
            f"{summary['points_outside_dem']} outside DEM, grid convergence {summary['convergence_deg_mean']:.1f} deg"
        )
    return 0


def cmd_exposure_run(args: argparse.Namespace) -> int:
    from .exposure import index as ex
    from .exposure import report as rp
    from .terrain import dem as demmod

    conn = db.connect(args.db)
    as_of = datetime.strptime(args.as_of, "%Y-%m-%dT%H:%M").replace(tzinfo=UTC)
    params = ex.ExposureParams(wind_level=args.wind_level, window_hours=args.window_hours)
    if args.peak:
        result = ex.peak_exposure(conn, args.peak, as_of, params, allow_stitched=not args.forecasts_only)
        n = ex.store_exposure(conn, result)
        ranks = ex.relative_rank([p.m1_net for p in result.points])
        age = "unknown" if result.data_age_hours is None else f"{result.data_age_hours:.1f} h"
        print(f"{args.peak} summit grid, window ending {as_of:%Y-%m-%d %H:%M} UTC: {n} rows stored, "
              f"{sum(r is not None for r in ranks)} of {len(ranks)} points ranked by M1, data age {age}")
        return 0
    result = ex.route_exposure(conn, args.route, as_of, params, allow_stitched=not args.forecasts_only)
    ex.store_exposure(conn, result)
    stamp = as_of.strftime("%Y-%m-%dT%H:%M:%SZ")
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    md = rp.render_markdown(conn, args.route, stamp)
    name = f"{args.route}_{as_of.strftime('%Y%m%dT%H%MZ')}"
    (out / f"{name}.md").write_text(md, encoding="utf-8")
    dem_path = demmod.DEFAULT_DEM_DIR / f"{args.route}_mrdem30.tif"
    if dem_path.exists():
        rp.exposure_map(conn, args.route, stamp, dem_path, out / f"{name}.png")
    print(md)
    print(f"written to {out}/{name}.md")
    return 0


def _print_scored(rows: list[dict], as_of: datetime) -> None:
    print(f"exposure scored for the 72 h window ending {as_of:%Y-%m-%d %H:%M} UTC")
    for r in rows:
        what = f"{r['id']} ({'summit grid' if r['kind'] == 'peak' else 'route'})"
        if r["error"]:
            print(f"  {what:34s} not scored: {r['error']}")
        else:
            age = "unknown" if r["data_age_hours"] is None else f"{r['data_age_hours']:.1f} h"
            print(f"  {what:34s} {r['m1_ranked']:3d} of {r['points']:3d} points ranked by M1, data age {age}")


def cmd_exposure_all(args: argparse.Namespace) -> int:
    from .exposure import index as ex

    conn = db.connect(args.db)
    if args.as_of:
        as_of, why = datetime.strptime(args.as_of, "%Y-%m-%dT%H:%M").replace(tzinfo=UTC), "given"
    else:
        as_of, why = ex.default_as_of(conn)
    print(f"as of {why}")
    rows = ex.score_all(conn, as_of)
    _print_scored(rows, as_of)
    return 1 if any(r["error"] for r in rows) else 0


def cmd_obs_load(args: argparse.Namespace) -> int:
    from .observations.schema import load_file
    from .observations.store import store_observations

    conn = db.connect(args.db)
    total = 0
    for f in args.files:
        obs = load_file(Path(f))
        total += store_observations(conn, obs)
        print(f"{f}: {len(obs)} observations")
    n = conn.execute("SELECT COUNT(*), SUM(needs_review) FROM observations").fetchone()
    print(f"database now holds {n[0]} observations ({n[1] or 0} still need review)")
    return 0


def cmd_exposure_scan(args: argparse.Namespace) -> int:
    from .exposure import index as ex
    from .exposure.scan import scan

    conn = db.connect(args.db)
    rows = scan(
        conn, args.route, date.fromisoformat(args.start), date.fromisoformat(args.end), Path(args.out),
        hour_utc=args.hour, params=ex.ExposureParams(wind_level=args.wind_level),
    )
    active = [r for r in rows if r["m1_informative"]]
    print(f"{len(rows)} days scanned, {len(active)} with wind transport in M1; CSV: {args.out}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    import json

    from .health.coverage import coverage, render_table
    from .health.sources import sources_summary
    from .validation.stations import freshness

    conn = db.connect(args.db)
    now = datetime.now(UTC)
    rows = coverage(conn, now)
    if args.json:
        print(json.dumps([r.as_dict() for r in rows], indent=2))
    else:
        print(render_table(rows, now, sources_summary(conn), freshness(conn, now)))
        from .catalogue.elevenk import unplaced

        missing = unplaced()
        if missing:
            print(f"\nlisted peaks not loaded ({len(missing)}): no summit point yet (D77)")
            for p in missing:
                print(f"  {p['peak_id']:32s} {p['why']}")
    return 0


def cmd_stations_collect(args: argparse.Namespace) -> int:
    from .validation import stations as st

    conn = db.connect(args.db)
    report = st.collect(conn, days=args.days, raw_dir=Path(args.raw_dir))
    print(f"== stations: {report.stations} of {len(st.STATIONS)} collected, {report.rows_written} hourly rows upserted"
          f" (last {args.days} days)")
    for s in st.freshness(conn, datetime.now(UTC)):
        print(f"   {s['station_id']:>4d}  {s['name']:16s} newest {s['newest_utc'] or '-'}")
    for e in report.errors:
        print(f"   error: {e}")
    return 0 if not report.errors else 1


def cmd_avcan_forecasts(args: argparse.Namespace) -> int:
    from .avcan import forecasts as fc
    from .avcan.client import http_fetch

    conn = db.connect(args.db)
    report = fc.collect(conn, http_fetch, Path(args.raw_dir))
    print(f"== Avalanche Canada forecasts: {report.areas} areas, {report.forecasts} forecasts stored")
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    mapped = {r["peak_id"]: r for r in conn.execute("SELECT * FROM peak_forecast_areas")}
    for r in fc.current_for_peaks(conn, now):
        m = mapped[r["peak_id"]]
        print(f"   {r['peak_id']:18s} {r['area_title']}")
        print(f"   {'':18s} summit grid {m['points_inside']}/{m['points_total']} points inside"
              f"{'' if m['summit_inside'] else ' (summit point itself is outside this area)'}")
        if r["date_issued_utc"]:
            print(f"   {'':18s} issued {r['date_issued_utc']}, valid until {r['valid_until_utc']}"
                  f"{'' if r['still_valid'] else ' (expired)'} by {r['owner']}")
            print(f"   {'':18s} {r['url']}")
    for note in report.notes:
        print(f"   note: {note}")
    print("   These are Avalanche Canada's forecasts: read them there. Forecast text and ratings are not copied.")
    return 0


def cmd_avcan_min(args: argparse.Namespace) -> int:
    from .avcan import min as mn
    from .avcan.client import http_fetch

    conn = db.connect(args.db)
    since = date.fromisoformat(args.since)
    until = date.fromisoformat(args.until) if args.until else datetime.now(UTC).date()
    report = mn.collect(conn, http_fetch, since, until, Path(args.raw_dir), refresh=args.refresh)
    print(f"== MIN reports {since}..{until}: {report.windows} windows, {report.requests} requests")
    print(f"   {report.seen} reports seen, {report.kept} inside our regions, {report.unchanged} unchanged, "
          f"{report.rows_written} rows written")
    for region_id, n, newest in conn.execute(
        "SELECT region_id, COUNT(*), MAX(observed_utc) FROM min_submissions GROUP BY region_id ORDER BY region_id"
    ):
        print(f"   {region_id:12s} {n:5d} stored, newest observed {newest}")
    for note in report.notes:
        print(f"   note: {note}")
    for err in report.errors:
        print(f"   error: {err}")
    return 1 if report.errors else 0


def cmd_labels_propose(args: argparse.Namespace) -> int:
    from .labels import candidates as lc
    from .labels.rules import RULES

    conn = db.connect(args.db)
    r = lc.propose(conn)
    print(f"== label candidates from {r.reports} MIN reports ({r.without_text} without a raw text file)")
    print(f"   {r.new} new, {r.refreshed} refreshed (still to review), {r.kept_reviewed} already reviewed and kept")
    for rule_id, n in sorted(r.by_rule.items()):
        print(f"   {rule_id:24s} {n:4d}  proposes {RULES[rule_id].label:9s} {RULES[rule_id].description}")
    print("   Every candidate needs a person's review (app page 'Review labels'); none is accepted automatically.")
    return 0


def cmd_labels_stats(args: argparse.Namespace) -> int:
    from .labels import candidates as lc

    s = lc.stats(db.connect(args.db))
    print("== label candidates")
    print("   by status:  " + ", ".join(f"{k} {v}" for k, v in s["by_status"].items()))
    print("   by match:   " + (", ".join(f"{k} {v}" for k, v in sorted(s["by_match"].items())) or "none"))
    print(f"   reports with a candidate: {s['reports_with_candidates']}")
    print("   by status and label:")
    for status, label, n in s["by_label"]:
        print(f"     {status:9s} {label:10s} {n:4d}")
    print(f"   reviewed MIN labels promoted to observations: {s['promoted_observations']} "
          "(the B0 vs M1 scoring needs at least 10 reviewed labels)")
    return 0


def cmd_labels_promote(args: argparse.Namespace) -> int:
    from .labels.promote import promote

    r = promote(db.connect(args.db))
    print(f"== {r.promoted} observations from accepted candidates, {r.removed} removed (no accepted label left)")
    for sid in r.conflicts:
        print(f"   conflict, not promoted: {sid} has none_seen and a wind label accepted")
    return 0


def _as_of(text: str | None) -> datetime:
    if not text:
        return datetime.now(UTC)
    t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise SystemExit("--as-of needs a time zone, e.g. 2026-11-09T18:00Z")
    return t.astimezone(UTC)


def cmd_conditions_summary(args: argparse.Namespace) -> int:
    import json

    from .conditions.summary import render, summarise

    s = summarise(db.connect(args.db), args.peak, _as_of(args.as_of))
    print(json.dumps(s.as_dict(), indent=2) if args.json else render(s))
    return 0


def cmd_conditions_brief(args: argparse.Namespace) -> int:
    import json

    from .conditions.brief import render_brief
    from .conditions.summary import summarise

    b = render_brief(summarise(db.connect(args.db), args.peak, _as_of(args.as_of)))
    print(json.dumps(b.as_dict(), indent=2) if args.json else b.markdown)
    return 0


def cmd_conditions_compare(args: argparse.Namespace) -> int:
    import json

    from .conditions.compare import compare, render

    as_of = _as_of(args.as_of)
    rows = compare(db.connect(args.db), as_of)
    print(json.dumps([r.as_dict() for r in rows], indent=2) if args.json
          else render(rows, as_of.strftime("%Y-%m-%dT%H:%M:%SZ")))
    return 0


def cmd_evaluate(args: argparse.Namespace) -> int:
    from .evaluation import report as er

    e = er.evaluate(db.connect(args.db))
    path = er.write(e, Path(args.out_dir))
    print(f"== B0 vs M1: {e.status}; {e.usable} usable labels; report {path}")
    return 0


def cmd_topo_export(args: argparse.Namespace) -> int:
    from .exposure.index import default_as_of
    from .viewer import topo_map

    conn = db.connect(args.db)
    if args.as_of:
        as_of = datetime.strptime(args.as_of, "%Y-%m-%dT%H").replace(tzinfo=UTC)
    else:
        as_of, _ = default_as_of(conn)
    try:
        payload = topo_map.build(conn, args.peak, as_of)
    except ValueError as exc:
        print(f"cannot draw the map: {exc}", file=sys.stderr)
        return 1
    out = Path(args.out or f"data/processed/reports/{args.peak}-topo.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(topo_map.render(payload), encoding="utf-8")
    print(f"{out} ({out.stat().st_size / 1e6:.1f} MB), {payload['peak']['name']} as of {payload['as_of']}")
    for w in payload["windows"]:
        print(f"  {w['name']:11s} {w['hours_used']:2d} of {w['hours']} h with weather, {w['transport_hours']} h above "
              f"{payload['threshold_kmh']:.0f} km/h at the summit")
    return 0


def cmd_site_build(args: argparse.Namespace) -> int:
    from .viewer import site

    db.connect(args.db).close()  # create or migrate once, before the threads open it
    as_of = datetime.strptime(args.as_of, "%Y-%m-%dT%H").replace(tzinfo=UTC) if args.as_of else None
    out = Path(args.out)
    rows = site.build(args.db, out, as_of, peaks=args.peak, report=print)
    if not rows:
        print("no peaks in the database: run `mountain routes load` first", file=sys.stderr)
        return 1
    missing = [r for r in rows if not r["page"]]
    for r in missing:
        print(f"  {r['name']}: no map, {r['why']}")
    print(f"{len(rows) - len(missing)} of {len(rows)} peaks have a map. Open {(out / 'index.html').resolve()}")
    return 0


def cmd_daily(args: argparse.Namespace) -> int:
    from .daily import default_steps, describe, run_daily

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
    from .exposure import index as ex

    as_of, why = ex.default_as_of(conn)
    print(f"exposure as of {why}")
    _print_scored(ex.score_all(conn, as_of), as_of)
    bad = [s.name for s in result.steps if s.status not in ("ok", "not built")]
    print("all steps ok" if not bad else f"steps not ok: {', '.join(bad)}")
    return result.exit_code


def cmd_weather_summit_models(args: argparse.Namespace) -> int:
    from .health.sources import logged_run
    from .weather import multimodel as mm

    conn = db.connect(args.db)
    with logged_run(conn, mm.SOURCE_ID, "summit models") as run:
        rep = run.track(mm.Report())
        mm.collect(conn, mm.http_fetcher(), raw_dir=Path(args.raw_dir), peak_ids=args.peak or None, report=rep)
    for line in rep.notes + rep.errors:
        print(line)
    return 0 if not rep.errors else 1


def cmd_weather_summit(args: argparse.Namespace) -> int:
    from .weather import multimodel as mm

    conn = db.connect(args.db)
    start = datetime.strptime(args.start, "%Y-%m-%dT%H:%MZ").replace(tzinfo=UTC) if args.start else None
    hours, meta = mm.table(conn, args.peak, elev_m=args.elev, start=start, hours=args.hours)
    print(mm.format_table(hours, meta, every=args.every))
    return 0


def cmd_web_sources(args: argparse.Namespace) -> int:
    from .web.registry import load_sources

    for src in load_sources(Path(args.registry)).values():
        state = "allowed" if src.allowed else "not crawled"
        built = f"adapter {src.adapter}" if src.adapter else "no adapter"
        print(f"{src.source_id:24} {state:12} {built:14} terms checked {src.terms_checked or '-'}")
        print(f"    {src.terms_summary}")
    return 0


def cmd_hrdps_collect(args: argparse.Namespace) -> int:
    from .health.sources import logged_run
    from .weather import hrdps_grid as hg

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
    from .weather import hrdps_grid as hg

    print(hg.summary(db.connect(args.db)))
    return 0


def cmd_satellite_collect(args: argparse.Namespace) -> int:
    from datetime import time

    from .health.sources import logged_run
    from .satellite import sentinel

    conn = db.connect(args.db)
    now = datetime.combine(date.fromisoformat(args.until), time(23, 59, 59), UTC) if args.until else None
    with logged_run(conn, "sentinel2_l2a", "satellite collect") as run:
        report = run.track(sentinel.Report())
        sentinel.collect(conn, days=args.days, now=now, peaks=args.peak, report=report)
    for line in report.errors[:10] + report.notes:
        print(line)
    print(f"{report.rows_written} new scenes, {report.requests} requests, {len(report.errors)} errors")
    return 1 if report.errors else 0


def cmd_service_run(args: argparse.Namespace) -> int:
    from .service import run

    try:
        run.run_forever(Path(args.db), minutes=args.minutes)
    except run.AlreadyRunning as exc:
        print(exc)
        return 3
    return 0


def cmd_service_status(args: argparse.Namespace) -> int:
    from .service import autostart, jobs, run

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
    from .service import run

    stopped = run.request_stop()
    print("stopped" if stopped else "asked to stop, but it is still running")
    return 0 if stopped else 1


def cmd_service_on(args: argparse.Namespace) -> int:
    from .service import autostart

    print(autostart.on())
    return 0


def cmd_service_off(args: argparse.Namespace) -> int:
    from .service import autostart, run

    print(autostart.off())
    return 0 if run.request_stop() else 1


def cmd_service_publish(args: argparse.Namespace) -> int:
    from .service.publish import publish

    return 0 if publish(Path(args.db), Path(args.out)) else 1


def cmd_service_backup(args: argparse.Namespace) -> int:
    from .service import run

    out = run.backup(Path(args.db))
    print(f"copied and checked: {out} ({out.stat().st_size / 1e6:.0f} MB)")
    return 0


def cmd_web_crawl(args: argparse.Namespace) -> int:
    from .health.sources import logged_run
    from .web import cadence, explor8ion, mcr
    from .web.store import CrawlReport
    from .web.polite import PoliteFetcher
    from .web.registry import NotAllowed, load_sources, require_allowed

    sources = load_sources(Path(args.registry))
    if args.source not in sources:
        print(f"unknown source {args.source}; see mountain web sources")
        return 2
    try:
        src = require_allowed(sources[args.source])
    except NotAllowed as exc:
        print(f"not crawled: {exc}")
        return 2
    conn = db.connect(args.db)
    now = datetime.now(UTC)
    if args.if_due:
        is_due, why = cadence.due(conn, src.source_id, now)
        print(f"{src.source_id}: {'due' if is_due else 'not due'} ({why})")
        if not is_due:
            return 0
    adapters = {"mcr": mcr, "explor8ion": explor8ion}
    fetcher = PoliteFetcher(delay_s=src.delay_s)
    with logged_run(conn, src.source_id, "web crawl") as run:
        report = run.track(CrawlReport())
        adapters[src.adapter].crawl(conn, fetcher, Path(args.raw_dir), now=now, history=args.history, report=report)
    for line in report.notes + report.errors:
        print(line)
    return 0 if not report.errors else 1


def cmd_web_reparse(args: argparse.Namespace) -> int:
    from .web import explor8ion, mcr
    from .web.registry import load_sources

    adapters = {"mcr": mcr, "explor8ion": explor8ion}
    sources = load_sources(Path(args.registry))
    ids = [s for s in sources if sources[s].adapter in adapters] if args.source == "all" else [args.source]
    conn = db.connect(args.db)
    bad = 0
    for sid in ids:
        if sid not in sources or sources[sid].adapter not in adapters:
            print(f"{sid}: no adapter to re-read; see mountain web sources")
            return 2
        rep = adapters[sources[sid].adapter].reparse(conn, Path(args.raw_dir))
        for line in rep.notes + rep.errors:
            print(line)
        bad += len(rep.errors)
    return 0 if not bad else 1


def cmd_web_facts(args: argparse.Namespace) -> int:
    conn = db.connect(args.db)
    rows = conn.execute(
        """SELECT COALESCE(r.observed_date, r.published_date) AS d, r.title, r.url, f.label, f.peak_id, f.peak_how, f.quote
           FROM web_facts f JOIN web_reports r USING (url)
           ORDER BY d DESC, r.url, f.rule_id LIMIT ?""", (args.limit,)).fetchall()
    for d, title, url, label, peak, how, quote in rows:
        print(f"{d}  {label:9} {peak or '-':22} ({how or 'no peak'})  {title}\n    \"{quote}\"\n    {url}")
    print(f"{len(rows)} facts shown")
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    from . import search as sr

    conn = db.connect(args.db)
    if args.rebuild:
        sr.ensure_index(conn, force=True)
    hits = sr.search(conn, " ".join(args.query), kind=args.kind, peak_id=args.peak, since=args.since, limit=args.limit)
    for h in hits:
        where = f" · {h.peak_id}" if h.peak_id else ""
        print(f"{h.day or '':10}  {h.kind:11} {h.title}{where}")
        if h.snippet:
            print(f"    {h.snippet}")
        if h.url:
            print(f"    {h.url}")
    n = sr.counts(conn)
    print(f"{len(hits)} results; index holds " + ", ".join(f"{n.get(k, 0)} {k}" for k in sr.KINDS))
    return 0


def cmd_capture_add(args: argparse.Namespace) -> int:
    from . import capture as cp

    if bool(args.text) == bool(args.file):
        print("give the post as --text or --file (one of them)")
        return 2
    text = args.text or Path(args.file).read_text(encoding="utf-8")
    conn = db.connect(args.db)
    try:
        saved = cp.add(conn, text, url=args.url, platform=args.platform, author=args.author, posted=args.posted,
                       observed=args.trip_date, peak_id=args.peak, note=args.note, raw_dir=Path(args.raw_dir))
    except cp.CaptureError as exc:
        print(f"not saved: {exc}")
        return 2
    print(f"capture {saved.capture_id} {'saved' if saved.new else 'updated (same text as before)'}; "
          f"text kept privately in {saved.raw_path}")
    for f in saved.facts:
        print(f"  {f.label:9} {f.peak_id or '-':20} ({f.peak_how or 'no peak'})  \"{f.quote}\"")
    if not saved.facts:
        print("  no wind facts found by the phrase rules")
    return 0


def cmd_capture_list(args: argparse.Namespace) -> int:
    from . import capture as cp

    conn = db.connect(args.db)
    rows = cp.recent(conn, args.limit)
    for c in rows:
        when = c["observed_date"] or c["posted_date"] or c["captured_utc"][:10]
        print(f"{c['capture_id']:4}  {when}  {c['platform']:9} {c['author'] or '-':20} {c['url'] or ''}")
        for f in c["facts"]:
            print(f"        {f['label']:9} {f['peak_id'] or '-':20} \"{f['quote']}\"")
    print(f"{len(rows)} captures shown")
    return 0


def cmd_capture_reextract(args: argparse.Namespace) -> int:
    from . import capture as cp

    n, f = cp.reextract(db.connect(args.db))
    print(f"{n} captures re-read, {f} facts")
    return 0


def cmd_extract_llm(args: argparse.Namespace) -> int:
    from .extract import llm

    conn = db.connect(args.db)
    try:
        model = llm.LocalModel(model=args.model, base_url=args.base_url)
    except llm.NotLocal as exc:
        print(f"refused: {exc}")
        return 2
    kinds = ("web_report", "capture", "min") if args.kind == "all" else (args.kind,)

    def checked_inputs():
        items = llm.texts(conn, Path(args.raw_dir), kinds)
        check = getattr(args, "batch_check", lambda: None)
        while True:
            check()
            item = next(items, None)
            if item is None:
                return
            yield item

    rep = llm.run(conn, model, checked_inputs(), limit=args.limit)
    for line in rep.notes:
        print(line)
    return 0 if not rep.failed else 1


def cmd_extract_sample(args: argparse.Namespace) -> int:
    from .extract import evaluate as ev

    rows = ev.sample(db.connect(args.db), args.n)
    ev.write_csv(rows, Path(args.out))
    by = {m: sum(r["method"] == m for r in rows) for m in ("rules", "llm")}
    print(f"wrote {len(rows)} facts to {args.out} ({by['rules']} rules, {by['llm']} local model). "
          "Mark the correct column y or n, then run: mountain extract precision --file " + args.out)
    return 0


def cmd_extract_precision(args: argparse.Namespace) -> int:
    from .extract import evaluate as ev

    for p in ev.precision(Path(args.file)):
        print(p.line())
    return 0


def cmd_extract_compare(args: argparse.Namespace) -> int:
    from .extract import evaluate as ev

    for k, v in ev.compare(db.connect(args.db)).items():
        print(f"{k:18} {v}")
    return 0


def cmd_extract_facts(args: argparse.Namespace) -> int:
    conn = db.connect(args.db)
    rows = conn.execute("""SELECT f.kind, f.ref, f.label, f.aspect, f.peak_id, f.peak_how, f.quote, r.model
                           FROM llm_facts f JOIN llm_reads r USING (read_id) ORDER BY r.read_utc DESC LIMIT ?""",
                        (args.limit,)).fetchall()
    for kind, ref, label, aspect, peak, how, quote, model in rows:
        print(f"{label:9} {aspect or '-':3} {peak or '-':20} ({how or 'no peak'})  \"{quote}\"\n    {kind} {ref}  [{model}]")
    print(f"{len(rows)} facts shown")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mountain", description="Mountain Software research pipeline")
    parser.add_argument("--db", default=str(db.DEFAULT_DB_PATH), help="SQLite database path")
    sub = parser.add_subparsers(dest="command", required=True)

    routes = sub.add_parser("routes", help="route tracks and route points").add_subparsers(dest="action", required=True)
    load = routes.add_parser("load", help="load every track and summit grid in the manifest into the database")
    load.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    load.add_argument("--force", action="store_true", help="reload even if unchanged (deletes downstream results)")
    load.set_defaults(func=cmd_routes_load)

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

    terrain = sub.add_parser("terrain", help="DEM terrain features").add_subparsers(dest="action", required=True)
    tc = terrain.add_parser("compute", help="terrain features and Sx for route points (reads MRDEM-30)")
    tc.add_argument("--route", action="append", help="route_id (repeatable; default all loaded routes and peaks)")
    tc.add_argument("--peak", action="append", help="peak_id with a summit grid (repeatable)")
    tc.set_defaults(func=cmd_terrain_compute)

    exposure = sub.add_parser("exposure", help="relative exposure to potential wind loading").add_subparsers(
        dest="action", required=True
    )
    er = exposure.add_parser("run", help="B0 and M1 for one route or one summit grid, window ending at --as-of")
    target = er.add_mutually_exclusive_group(required=True)
    target.add_argument("--route")
    target.add_argument("--peak", help="peak_id: score its summit grid instead of a route")
    er.add_argument("--as-of", required=True, help="UTC time YYYY-MM-DDTHH:MM (end of the window)")
    er.add_argument("--window-hours", type=int, default=72)
    er.add_argument("--wind-level", choices=["blend", "700hPa", "hybrid", "10m"], default="blend")
    er.add_argument("--forecasts-only", action="store_true", help="never fall back to stitched archive values")
    er.add_argument("--out-dir", default="data/processed/reports")
    er.set_defaults(func=cmd_exposure_run)
    ea = exposure.add_parser("all", help="B0 and M1 for every route and summit grid, stored for the app")
    ea.add_argument("--as-of", help="UTC YYYY-MM-DDTHH:MM (default: now, or the newest hour with weather when data is stale)")
    ea.set_defaults(func=cmd_exposure_all)
    es = exposure.add_parser("scan", help="run B0/M1 once a day over a date range and write a CSV")
    es.add_argument("--route", required=True)
    es.add_argument("--start", required=True)
    es.add_argument("--end", required=True)
    es.add_argument("--hour", type=int, default=18, help="UTC hour the daily window ends (18 = noon MDT)")
    es.add_argument("--wind-level", choices=["blend", "700hPa", "hybrid", "10m"], default="blend")
    es.add_argument("--out", default="data/processed/reports/scan.csv")
    es.set_defaults(func=cmd_exposure_scan)

    obs = sub.add_parser("obs", help="field observations").add_subparsers(dest="action", required=True)
    ol = obs.add_parser("load", help="check and load observation TOML files")
    ol.add_argument("files", nargs="+")
    ol.set_defaults(func=cmd_obs_load)

    status = sub.add_parser("status", help="data coverage and freshness per route")
    status.add_argument("--json", action="store_true", help="print one JSON object per route")
    status.set_defaults(func=cmd_status)

    avcan = sub.add_parser("avcan", help="Avalanche Canada official forecasts").add_subparsers(dest="action", required=True)
    af = avcan.add_parser("forecasts", help="fetch forecast areas and current forecasts; map peaks to areas")
    af.add_argument("--raw-dir", default="data/raw/avcan")
    af.set_defaults(func=cmd_avcan_forecasts)
    am = avcan.add_parser("min", help="Mountain Information Network reports inside our regions (31-day windows)")
    am.add_argument("--since", required=True, help="first observation day YYYY-MM-DD")
    am.add_argument("--until", help="last observation day YYYY-MM-DD (default: today UTC)")
    am.add_argument("--raw-dir", default="data/raw/min")
    am.add_argument("--refresh", action="store_true", help="fetch details again for reports already stored")
    am.set_defaults(func=cmd_avcan_min)

    stations = sub.add_parser("stations", help="Avalanche Canada ridge-top weather stations").add_subparsers(
        dest="action", required=True)
    sc = stations.add_parser("collect", help="upsert the last days of hourly measurements for the chosen stations")
    sc.add_argument("--days", type=int, default=7)
    sc.add_argument("--raw-dir", default="data/raw")
    sc.set_defaults(func=cmd_stations_collect)

    labels = sub.add_parser("labels", help="wind-effect label candidates from MIN reports").add_subparsers(
        dest="action", required=True)
    labels.add_parser("propose", help="run the rules over stored MIN reports").set_defaults(func=cmd_labels_propose)
    labels.add_parser("stats", help="counts by review status and label").set_defaults(func=cmd_labels_stats)
    labels.add_parser("promote", help="turn accepted candidates into observations").set_defaults(func=cmd_labels_promote)

    cond = sub.add_parser("conditions", help="per-peak conditions summaries").add_subparsers(dest="action", required=True)
    cs = cond.add_parser("summary", help="weather, exposure and official forecast for one peak, as known at a time")
    cs.add_argument("--peak", required=True)
    cs.add_argument("--as-of", help="UTC time, e.g. 2026-11-09T18:00Z (default: now)")
    cs.add_argument("--json", action="store_true")
    cs.set_defaults(func=cmd_conditions_summary)
    cb = cond.add_parser("brief", help="plain-language brief from the summary, every sentence with its evidence")
    cb.add_argument("--peak", required=True)
    cb.add_argument("--as-of", help="UTC time, e.g. 2026-11-09T18:00Z (default: now)")
    cb.add_argument("--json", action="store_true")
    cb.set_defaults(func=cmd_conditions_brief)
    cc = cond.add_parser("compare", help="every peak side by side for one time (not ranked)")
    cc.add_argument("--as-of", help="UTC time, e.g. 2026-11-09T18:00Z (default: now)")
    cc.add_argument("--json", action="store_true")
    cc.set_defaults(func=cmd_conditions_compare)

    ev = sub.add_parser("evaluate", help="score B0 and M1 against reviewed labels; write a research-log note")
    ev.add_argument("--out-dir", default="docs/research-log")
    ev.set_defaults(func=cmd_evaluate)

    web = sub.add_parser("web", help="public mountain reports from websites cleared in the source registry").add_subparsers(
        dest="action", required=True)
    ws = web.add_parser("sources", help="every website in the registry, whether it may be crawled and why")
    ws.add_argument("--registry", default="data/sources/web_sources.toml")
    ws.set_defaults(func=cmd_web_sources)
    wc = web.add_parser("crawl", help="new reports from one source (robots.txt obeyed, one request per 10 s)")
    wc.add_argument("--source", default="web_mcr")
    wc.add_argument("--history", type=int, default=0, help="also read up to N older reports not yet stored")
    wc.add_argument("--if-due", action="store_true", help="crawl only if the storm-aware interval has passed")
    wc.add_argument("--registry", default="data/sources/web_sources.toml")
    wc.add_argument("--raw-dir", default="data/raw/web")
    wc.set_defaults(func=cmd_web_crawl)
    cap = sub.add_parser("capture", help="posts you paste by hand (private; facts by the phrase rules)").add_subparsers(
        dest="action", required=True)
    ca = cap.add_parser("add", help="store one pasted post: text kept privately in data/raw/captures/, facts in the database")
    ca.add_argument("--text")
    ca.add_argument("--file", help="a UTF-8 text file holding the post")
    ca.add_argument("--url")
    ca.add_argument("--platform", default="other", choices=("facebook", "instagram", "forum", "email", "website", "other"))
    ca.add_argument("--author")
    ca.add_argument("--posted", help="YYYY-MM-DD the post was published")
    ca.add_argument("--trip-date", help="YYYY-MM-DD the poster was out")
    ca.add_argument("--peak", help="peak_id, when the post is about one peak")
    ca.add_argument("--note")
    ca.add_argument("--raw-dir", default="data/raw/captures")
    ca.set_defaults(func=cmd_capture_add)
    cl = cap.add_parser("list", help="newest captures with their facts")
    cl.add_argument("--limit", type=int, default=20)
    cl.set_defaults(func=cmd_capture_list)
    cr = cap.add_parser("reextract", help="facts again from every capture's saved text (after a rule change)")
    cr.set_defaults(func=cmd_capture_reextract)
    exa = sub.add_parser("extract", help="wind facts from a local language model, and how often each method is right").add_subparsers(
        dest="action", required=True)
    el = exa.add_parser("llm", help="the local model (LM Studio, this PC only) reads texts allowed to go to a model")
    el.add_argument("--model", default="openai/gpt-oss-20b")
    el.add_argument("--base-url", default="http://localhost:1234/v1")
    el.add_argument("--kind", default="all", choices=("all", "web_report", "capture", "min"))
    el.add_argument("--limit", type=int, help="read at most this many new texts")
    el.add_argument("--raw-dir", default="data/raw/web")
    el.set_defaults(func=cmd_extract_llm)
    ef = exa.add_parser("facts", help="newest facts the local model proposed (quotes checked against the text)")
    ef.add_argument("--limit", type=int, default=30)
    ef.set_defaults(func=cmd_extract_facts)
    ec = exa.add_parser("compare", help="rules and local model on the same texts")
    ec.set_defaults(func=cmd_extract_compare)
    es = exa.add_parser("sample", help="a CSV of facts from each method for you to mark right or wrong")
    es.add_argument("--n", type=int, default=30, help="facts per method")
    es.add_argument("--out", default="data/processed/extract_check.csv")
    es.set_defaults(func=cmd_extract_sample)
    ep = exa.add_parser("precision", help="precision per method from your marked CSV, with a 95%% interval")
    ep.add_argument("--file", default="data/processed/extract_check.csv")
    ep.set_defaults(func=cmd_extract_precision)
    se = sub.add_parser("search", help="search peaks, web reports, MIN reports and observations (titles, places, quotes)")
    se.add_argument("query", nargs="+", help="words that must all appear; word* matches a prefix")
    se.add_argument("--kind", choices=("peak", "web_report", "min_report", "observation", "capture"))
    se.add_argument("--peak", help="only results tied to this peak_id")
    se.add_argument("--since", help="only results dated on or after YYYY-MM-DD")
    se.add_argument("--limit", type=int, default=20)
    se.add_argument("--rebuild", action="store_true", help="rebuild the index first (it also rebuilds itself on change)")
    se.set_defaults(func=cmd_search)
    wr = web.add_parser("reparse", help="facts again from cached raw pages after a rule change (no requests)")
    wr.add_argument("--source", default="all")
    wr.add_argument("--registry", default="data/sources/web_sources.toml")
    wr.add_argument("--raw-dir", default="data/raw/web")
    wr.set_defaults(func=cmd_web_reparse)
    wf = web.add_parser("facts", help="newest wind facts found in stored reports, with quotes and links")
    wf.add_argument("--limit", type=int, default=30)
    wf.set_defaults(func=cmd_web_facts)

    topo = sub.add_parser("topo", help="3D topo map of one peak with every terrain cell scored").add_subparsers(
        dest="action", required=True)
    te = topo.add_parser("export", help="write the map as one HTML file (needs the internet for the map tiles)")
    te.add_argument("--peak", required=True)
    te.add_argument("--as-of", help="UTC hour YYYY-MM-DDTHH (default: now, or the newest stored weather)")
    te.add_argument("--out", help="file to write (default: data/processed/reports/<peak>-topo.html)")
    te.set_defaults(func=cmd_topo_export)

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

    site = sub.add_parser("site", help="a small website: every peak on one page, and a topo map page for each").add_subparsers(
        dest="action", required=True)
    sb = site.add_parser("build", help="write the website (the maps need the internet)")
    sb.add_argument("--as-of", help="UTC hour YYYY-MM-DDTHH (default: now, or the newest stored weather)")
    sb.add_argument("--peak", action="append", help="only this peak; repeat for more")
    sb.add_argument("--out", default="data/processed/site", help="folder to write (default: %(default)s)")
    sb.set_defaults(func=cmd_site_build)

    daily = sub.add_parser("daily", help="run every collector once, each guarded (for a scheduler; nothing is scheduled)")
    daily.add_argument("--dry-run", action="store_true", help="print the steps without running them")
    daily.add_argument("--raw-dir", default="data/raw")
    daily.set_defaults(func=cmd_daily)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    from .weather.openmeteo import OpenMeteoError, RateLimited

    try:
        # Console entry points only. Fixture callers and dry runs stay independent.
        jobs = {
            cmd_daily: "mountain-daily", cmd_extract_llm: "mountain-extract",
            cmd_weather_backfill: "mountain-backfill", cmd_terrain_compute: "mountain-terrain",
        }
        if argv is None and args.func in jobs and not getattr(args, "dry_run", False):
            with batch(jobs[args.func]) as job:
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


if __name__ == "__main__":
    sys.exit(main())
