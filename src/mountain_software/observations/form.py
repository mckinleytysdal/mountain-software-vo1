"""Turn a filled-in observation form into a checked TOML file (P3-01).

Analogy: the form is the guidebook's route card. You fill the boxes; before
the card goes into the binder, someone checks every box is readable and in
the allowed words. Here that check is ``schema.parse_observation``: nothing
is written unless it passes, and the written file is read back and checked
again, so the file on disk is exactly what the loader accepts.

Python's standard library reads TOML (``tomllib``) but does not write it, so
``to_toml`` writes the small subset the observation schema uses: strings,
numbers, true/false, dates and times with a time zone, lists of strings,
and the ``[[observations.evidence]]`` tables.
"""

from __future__ import annotations

import json
import math
import re
import tomllib
from datetime import date, datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .schema import LOCAL_TZ, Observation, ObservationError, parse_observation

DEFAULT_FOLDER = Path("data/observations/own")

# Template order (templates/field_observation.toml). A key not listed here is
# refused, so a typo in a form field never disappears silently.
FIELD_ORDER = (
    "obs_key", "source_type", "observer", "observed_at", "time_precision", "confidence", "published_at",
    "peak_id", "route_id", "lat", "lon", "elev_m", "landform", "aspect_deg", "location_note",
    "forecast_source", "forecast_issue",
    "wind_speed_kmh", "wind_from_deg", "wind_method", "wind_kind",
    "air_temp_c", "precip_type", "cloud", "visibility",
    "surface_type", "penetration_cm", "penetration_mode", "new_snow_cm", "transport_signs", "wind_effect",
    "avalanche_seen", "avalanche_aspect_deg", "avalanche_elev_m", "avalanche_size", "avalanche_type",
    "avalanche_age", "avalanche_trigger",
    "bergschrund", "bridge_quality",
    "photo_files", "is_negative", "needs_review", "sentence",
)
EVIDENCE_KEYS = ("kind", "text", "url", "author", "published", "note")


def local_time(day: date, clock: time, tz_name: str = "America/Edmonton") -> datetime:
    """A date and clock time read in a named time zone, as an aware datetime (the offset in force that day is picked for you)."""
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ObservationError(f"time zone {tz_name!r} is not known; use e.g. America/Edmonton or UTC") from exc
    return datetime.combine(day, clock.replace(tzinfo=None), tzinfo=tz)


def _value(v: Any, key: str) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if not math.isfinite(v):
            raise ObservationError(f"{key}: {v} is not a usable number")
        return repr(v)
    if isinstance(v, datetime):
        if v.tzinfo is None:
            raise ObservationError(f"{key}: time has no time zone")
        return v.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, str):
        # A JSON string with non-ASCII kept is a valid TOML basic string.
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_value(x, key) for x in v) + "]"
    raise ObservationError(f"{key}: cannot write a value of type {type(v).__name__}")


def _empty(v: Any) -> bool:
    return v is None or v == "" or v == [] or v == ()


def to_toml(fields: dict[str, Any]) -> str:
    """One ``[[observations]]`` block. Empty values are left out, as the template says."""
    unknown = sorted(set(fields) - set(FIELD_ORDER) - {"evidence"})
    if unknown:
        raise ObservationError(f"unknown field(s): {', '.join(unknown)}")
    lines = ["[[observations]]"]
    lines += [f"{k} = {_value(fields[k], k)}" for k in FIELD_ORDER if k in fields and not _empty(fields[k])]
    for ev in fields.get("evidence") or []:
        bad = sorted(set(ev) - set(EVIDENCE_KEYS))
        if bad:
            raise ObservationError(f"evidence: unknown field(s): {', '.join(bad)}")
        lines += ["", "[[observations.evidence]]"]
        lines += [f"{k} = {_value(ev[k], 'evidence.' + k)}" for k in EVIDENCE_KEYS if k in ev and not _empty(ev[k])]
    return "\n".join(lines) + "\n"


def _clean(fields: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in fields.items() if not _empty(v)}
    if out.get("evidence"):
        out["evidence"] = [{k: v for k, v in e.items() if not _empty(v)} for e in out["evidence"]]
        out["evidence"] = [e for e in out["evidence"] if e]
    return out


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "no-peak"


def next_path(folder: Path, observed_at: datetime, peak_id: str | None, prefix: str = "") -> tuple[str, Path]:
    """``<prefix><local date>-<peak>-<n>``: the first n whose file does not exist yet."""
    stem = f"{prefix}{observed_at.astimezone(LOCAL_TZ).date().isoformat()}-{_slug(peak_id or 'no-peak')}"
    n = 1
    while (folder / f"{stem}-{n}.toml").exists():
        n += 1
    return f"{stem}-{n}", folder / f"{stem}-{n}.toml"


def check(fields: dict[str, Any]) -> Observation:
    """Validate form fields exactly as the loader will. Raises ObservationError with a plain message."""
    return parse_observation(_clean(fields))


def write_observation(fields: dict[str, Any], folder: Path = DEFAULT_FOLDER, prefix: str = "") -> Path:
    """Check, write and re-read one observation. Returns the new file; writes nothing when a check fails.

    ``obs_key`` defaults to the file name stem. An existing file is never
    overwritten: the next free number is used. ``prefix`` keeps keys from
    different folders apart (report links use ``report-``).
    """
    fields = _clean(fields)
    observed = fields.get("observed_at")
    if not isinstance(observed, datetime):
        raise ObservationError("missing required field 'observed_at' (a date and time with a time zone)")
    key, path = next_path(Path(folder), observed, fields.get("peak_id"), prefix)
    fields.setdefault("obs_key", key)
    parse_observation(fields)
    text = to_toml(fields)
    entries = tomllib.loads(text)["observations"]
    if len(entries) != 1:
        raise ObservationError("internal: written TOML did not hold exactly one observation")
    parse_observation(entries[0])  # the text itself passes, not only the dict
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "x", encoding="utf-8", newline="\n") as fh:  # "x": never overwrite
        fh.write(f"# Written by the Mountain Software observation form. Load with: uv run mountain obs load {path.as_posix()}\n")
        fh.write(text)
    return path
