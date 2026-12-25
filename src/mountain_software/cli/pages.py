"""Commands that draw: the topo map of one peak and the website of all peaks."""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

from .. import db


def cmd_topo_export(args: argparse.Namespace) -> int:
    from ..exposure.index import default_as_of
    from ..viewer import topo_map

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
    from ..viewer import site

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


def add_commands(sub) -> None:
    topo = sub.add_parser("topo", help="3D topo map of one peak with every terrain cell scored").add_subparsers(
        dest="action", required=True)
    te = topo.add_parser("export", help="write the map as one HTML file (needs the internet for the map tiles)")
    te.add_argument("--peak", required=True)
    te.add_argument("--as-of", help="UTC hour YYYY-MM-DDTHH (default: now, or the newest stored weather)")
    te.add_argument("--out", help="file to write (default: data/processed/reports/<peak>-topo.html)")
    te.set_defaults(func=cmd_topo_export)

    site = sub.add_parser("site", help="a small website: every peak on one page, and a topo map page for each").add_subparsers(
        dest="action", required=True)
    sb = site.add_parser("build", help="write the website (the maps need the internet)")
    sb.add_argument("--as-of", help="UTC hour YYYY-MM-DDTHH (default: now, or the newest stored weather)")
    sb.add_argument("--peak", action="append", help="only this peak; repeat for more")
    sb.add_argument("--out", default="data/processed/site", help="folder to write (default: %(default)s)")
    sb.set_defaults(func=cmd_site_build)
