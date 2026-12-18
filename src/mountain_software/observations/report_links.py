"""Other people's trip reports as links plus facts you extract by hand (P3-04).

Analogy: a library card, not a photocopy. We write down where the report
lives (the link), who wrote it, when they were out, and the few facts we read
in it ("east side loaded above 2,800 m"), in our own words. At most a short
quote (200 characters) is kept as evidence; the report itself stays on its
site.

Each entry becomes one observation (``source_type = "other_report"``,
confidence ``low`` unless you choose otherwise) written through the same
checked path as the field form, to git-ignored ``data/observations/reports/``.
"""

from __future__ import annotations

import sqlite3
from datetime import date, time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .form import local_time, write_observation
from .schema import QUOTE_MAX, ObservationError, load_file
from .store import store_observations

DEFAULT_FOLDER = Path("data/observations/reports")
FACT_FIELDS = (
    "wind_effect", "landform", "aspect_deg", "elev_m", "surface_type", "transport_signs", "new_snow_cm",
    "wind_speed_kmh", "wind_from_deg", "location_note", "avalanche_seen", "is_negative",
)


def check_url(url: str) -> str:
    url = (url or "").strip()
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ObservationError("a report needs its link (an http or https address); the link is the evidence")
    return url


def report_fields(
    *,
    url: str,
    author: str,
    trip_date: date,
    peak_id: str,
    summary: str,
    facts: dict[str, Any] | None = None,
    quote: str = "",
    published: date | None = None,
    route_id: str | None = None,
    confidence: str = "low",
) -> dict[str, Any]:
    """The observation fields for one report. Raises ObservationError with a plain message."""
    url = check_url(url)
    if not peak_id:
        raise ObservationError("choose the peak the report is about")
    if not author.strip():
        raise ObservationError("give the report's author (name or handle as published)")
    quote = (quote or "").strip()
    if len(quote) > QUOTE_MAX:
        raise ObservationError(f"the quote is {len(quote)} characters; keep it to {QUOTE_MAX} or summarise it instead")
    bad = sorted(set(facts or {}) - set(FACT_FIELDS))
    if bad:
        raise ObservationError(f"unknown fact field(s): {', '.join(bad)}")
    evidence = {"kind": "link", "url": url, "author": author.strip(),
                "published": published.isoformat() if published else None, "text": quote or None,
                "note": "facts extracted by hand; the report stays on its site"}
    return {
        "source_type": "other_report",
        "observer": author.strip(),
        "observed_at": local_time(trip_date, time(0, 0)),
        "time_precision": "day",
        "published_at": local_time(published, time(0, 0)) if published else None,
        "confidence": confidence,
        "peak_id": peak_id,
        "route_id": route_id,
        "sentence": summary.strip(),
        **{k: v for k, v in (facts or {}).items()},
        "evidence": [evidence],
    }


def add_report_link(conn: sqlite3.Connection | None, folder: Path = DEFAULT_FOLDER, **kwargs) -> Path:
    """Check, write and (with ``conn``) load one report link. Returns the new file."""
    path = write_observation(report_fields(**kwargs), folder, prefix="report-")
    if conn is not None:
        store_observations(conn, load_file(path))
    return path
