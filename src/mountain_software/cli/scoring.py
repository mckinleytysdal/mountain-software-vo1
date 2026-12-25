"""Commands that score and explain: exposure runs, conditions per peak, evaluation and data coverage."""

from __future__ import annotations

import argparse
from datetime import UTC, date, datetime
from pathlib import Path

from .. import db


def cmd_exposure_run(args: argparse.Namespace) -> int:
    from ..exposure import index as ex
    from ..exposure import report as rp
    from ..terrain import dem as demmod

    conn = db.connect(args.db)
    as_of = datetime.strptime(args.as_of, "%Y-%m-%dT%H:%M").replace(tzinfo=UTC)
    try:
        params = ex.ExposureParams(wind_level=args.wind_level, window_hours=args.window_hours)
    except ValueError as exc:
        print(exc)
        return 2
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


def print_scored(rows: list[dict], as_of: datetime) -> None:
    print(f"exposure scored for the 72 h window ending {as_of:%Y-%m-%d %H:%M} UTC")
    for r in rows:
        what = f"{r['id']} ({'summit grid' if r['kind'] == 'peak' else 'route'})"
        if r["error"]:
            print(f"  {what:34s} not scored: {r['error']}")
        else:
            age = "unknown" if r["data_age_hours"] is None else f"{r['data_age_hours']:.1f} h"
            print(f"  {what:34s} {r['m1_ranked']:3d} of {r['points']:3d} points ranked by M1, data age {age}")


def cmd_exposure_all(args: argparse.Namespace) -> int:
    from ..exposure import index as ex

    conn = db.connect(args.db)
    if args.as_of:
        as_of, why = datetime.strptime(args.as_of, "%Y-%m-%dT%H:%M").replace(tzinfo=UTC), "given"
    else:
        as_of, why = ex.default_as_of(conn)
    print(f"as of {why}")
    rows = ex.score_all(conn, as_of)
    print_scored(rows, as_of)
    return 1 if any(r["error"] for r in rows) else 0


def cmd_exposure_scan(args: argparse.Namespace) -> int:
    from ..exposure import index as ex
    from ..exposure.scan import scan

    conn = db.connect(args.db)
    rows = scan(
        conn, args.route, date.fromisoformat(args.start), date.fromisoformat(args.end), Path(args.out),
        hour_utc=args.hour, params=ex.ExposureParams(wind_level=args.wind_level),
    )
    active = [r for r in rows if r["m1_informative"]]
    print(f"{len(rows)} days scanned, {len(active)} with wind transport in M1; CSV: {args.out}")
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

    from ..conditions.summary import render, summarise

    s = summarise(db.connect(args.db), args.peak, _as_of(args.as_of))
    print(json.dumps(s.as_dict(), indent=2) if args.json else render(s))
    return 0


def cmd_conditions_brief(args: argparse.Namespace) -> int:
    import json

    from ..conditions.brief import render_brief
    from ..conditions.summary import summarise

    b = render_brief(summarise(db.connect(args.db), args.peak, _as_of(args.as_of)))
    print(json.dumps(b.as_dict(), indent=2) if args.json else b.markdown)
    return 0


def cmd_conditions_compare(args: argparse.Namespace) -> int:
    import json

    from ..conditions.compare import compare, render

    as_of = _as_of(args.as_of)
    rows = compare(db.connect(args.db), as_of)
    print(json.dumps([r.as_dict() for r in rows], indent=2) if args.json
          else render(rows, as_of.strftime("%Y-%m-%dT%H:%M:%SZ")))
    return 0


def cmd_evaluate(args: argparse.Namespace) -> int:
    from ..evaluation import report as er

    e = er.evaluate(db.connect(args.db))
    path = er.write(e, Path(args.out_dir))
    print(f"== B0 vs M1: {e.status}; {e.usable} usable labels; report {path}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    import json

    from ..health.coverage import coverage, render_table
    from ..health.sources import sources_summary
    from ..validation.stations import freshness

    conn = db.connect(args.db)
    now = datetime.now(UTC)
    rows = coverage(conn, now)
    if args.json:
        print(json.dumps([r.as_dict() for r in rows], indent=2))
    else:
        print(render_table(rows, now, sources_summary(conn), freshness(conn, now)))
        from ..catalogue.elevenk import unplaced

        missing = unplaced()
        if missing:
            print(f"\nlisted peaks not loaded ({len(missing)}): no summit point yet (D77)")
            for p in missing:
                print(f"  {p['peak_id']:32s} {p['why']}")
    return 0


def add_commands(sub) -> None:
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

    status = sub.add_parser("status", help="data coverage and freshness per route")
    status.add_argument("--json", action="store_true", help="print one JSON object per route")
    status.set_defaults(func=cmd_status)
