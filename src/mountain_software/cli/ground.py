"""Commands for the ground itself: tracks, summit grids and terrain features from the elevation model."""

from __future__ import annotations

import argparse
from pathlib import Path

from .. import db
from ..routes import DEFAULT_MANIFEST, load_all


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


def cmd_terrain_compute(args: argparse.Namespace) -> int:
    from ..terrain.pipeline import peak_terrain, route_terrain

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


def add_commands(sub) -> None:
    routes = sub.add_parser("routes", help="route tracks and route points").add_subparsers(dest="action", required=True)
    load = routes.add_parser("load", help="load every track and summit grid in the manifest into the database")
    load.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    load.add_argument("--force", action="store_true", help="reload even if unchanged (deletes downstream results)")
    load.set_defaults(func=cmd_routes_load)

    terrain = sub.add_parser("terrain", help="DEM terrain features").add_subparsers(dest="action", required=True)
    tc = terrain.add_parser("compute", help="terrain features and Sx for route points (reads MRDEM-30)")
    tc.add_argument("--route", action="append", help="route_id (repeatable; default all loaded routes and peaks)")
    tc.add_argument("--peak", action="append", help="peak_id with a summit grid (repeatable)")
    tc.set_defaults(func=cmd_terrain_compute)
