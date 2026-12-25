"""A small website from the database (P6-09): a start page with every peak, and one topo map page per peak.

Plain files, no server: open ``index.html``. The maps ask NRCan and AWS for the
tiles in view, so they need the internet. The peak pages hold report titles,
dates and links, so the folder stays in git-ignored ``data/processed/``.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from .. import db
from ..exposure import index as ex
from ..exposure import surface as sf
from . import topo_map as tm
from .data import _q
from .route_map import PALETTE

TEMPLATE = Path(__file__).with_name("site_index.html")


def build(db_path: Path | str, out: Path, as_of: datetime | None = None, params: ex.ExposureParams | None = None,
          peaks: list[str] | None = None, report: Callable[[str], None] = lambda s: None,
          links: list[dict] | None = None, now: datetime | None = None) -> list[dict]:
    """Write the site to ``out`` and return one dict per peak. A peak without data is listed with the reason."""
    conn = db.connect(db_path)
    as_of = as_of or ex.default_as_of(conn)[0]
    rows = _q(conn, "SELECT peak_id AS id, name, published_elev_m AS elev_m, summit_lat AS lat, summit_lon AS lon FROM peaks "
                    "WHERE summit_lat IS NOT NULL ORDER BY name")
    from ..service.jobs import health

    sources = [asdict(h) for h in health(conn, now or datetime.now(UTC))]
    conn.close()
    if peaks is not None:
        rows = [r for r in rows if r["id"] in peaks]
    (out / "peaks").mkdir(parents=True, exist_ok=True)

    def one(row: dict) -> dict:
        own = db.connect(db_path)  # sqlite connections stay in their thread
        try:
            payload = tm.build(own, row["id"], as_of, params)
        except (ValueError, sqlite3.Error) as exc:
            return {**row, "page": None, "why": str(exc), "windows": []}
        finally:
            own.close()
        page = f"peaks/{row['id']}.html"
        (out / page).write_text(tm.render(payload, home="../index.html"), encoding="utf-8")
        report(f"  {row['name']}")
        return {**row, "page": page, "why": None, "windows": payload["windows"]}

    with ThreadPoolExecutor(max_workers=6) as pool:
        done = list(pool.map(one, rows))
    data = {"as_of": as_of.astimezone(UTC).strftime(tm.FMT), "peaks": done, "palette": PALETTE, "label": tm.LABEL,
            "avcan": tm.AVCAN, "links": links or [], "sources": sources, "method": sf.METHOD_VERSION,
            "threshold_kmh": (params or ex.ExposureParams()).transport_threshold_kmh}
    text = json.dumps(data, separators=(",", ":"), ensure_ascii=True).replace("<", "\\u003c")
    (out / "index.html").write_text(TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", text), encoding="utf-8")
    return done
