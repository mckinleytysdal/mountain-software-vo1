"""Score every peak, build the whole website beside the old one, then swap them (P6-13).

A reader never sees half a site: the new folder takes the old one's name only when it is complete.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from .. import db
from ..exposure import index as ex
from ..satellite import page as snow_page
from ..viewer import range_page, site

SITE = Path("data/processed/site")


def swap(new: Path, live: Path) -> None:
    old = live.with_name(live.name + ".old")
    if old.exists():
        shutil.rmtree(old)  # the previous build, made by this function
    if live.exists():
        live.rename(old)
    try:
        new.rename(live)
    except OSError:
        if old.exists() and not live.exists():
            old.rename(live)
        raise
    shutil.rmtree(old, ignore_errors=True)


def publish(db_path: Path, out: Path = SITE, now: datetime | None = None, say: Callable[[str], None] = print) -> int:
    """Returns the number of peaks with a map."""
    conn = db.connect(db_path)
    as_of, why = ex.default_as_of(conn)
    scored = ex.score_all(conn, as_of)
    failed = [r["id"] for r in scored if r["error"]]
    say(f"{len(scored) - len(failed)} of {len(scored)} targets scored as of {why}"
        + (f"; not scored: {', '.join(failed)}" if failed else ""))
    new = out.with_name(out.name + ".new")
    if new.exists():
        shutil.rmtree(new)  # left by an interrupted build
    links = []
    if range_page.build(conn, new):
        links.append({"href": "range.html", "title": "Wind over the whole range"})
    if snow_page.build(conn, new):
        links.append({"href": "snow.html", "title": "Snow seen from satellite"})
    conn.close()
    rows = site.build(db_path, new, as_of, links=links, now=now or datetime.now(UTC))
    made = sum(1 for r in rows if r["page"])
    if not made:
        raise RuntimeError("no peak has a map, so the old website stays")
    swap(new, out)
    say(f"website rebuilt: {made} of {len(rows)} peaks" + "".join(f", {x['title'].lower()}" for x in links))
    return made
