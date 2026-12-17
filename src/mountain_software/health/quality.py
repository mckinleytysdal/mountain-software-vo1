"""Range checks on stored weather values.

A value outside what the atmosphere can do near these peaks is almost
certainly a data error (a unit slip, a sentinel number, a broken run). We
keep the value and attach a flag, so nothing disappears silently and the
evidence for the flag stays in the database. Nothing is ever dropped.

The limits are wide on purpose: they catch broken data, not unusual
weather. Statistical outlier checks are a later upgrade.
"""

from __future__ import annotations

METHOD_VERSION = "range-check-v1"

# column -> (lowest allowed, highest allowed), inclusive. None = no limit.
LIMITS: dict[str, tuple[float | None, float | None]] = {
    "wind_speed_10m_kmh": (0.0, 250.0),
    "wind_gusts_10m_kmh": (0.0, 250.0),
    "wind_speed_700hpa_kmh": (0.0, 250.0),
    "temperature_2m_c": (-60.0, 40.0),
    "temperature_700hpa_c": (-60.0, 40.0),
    "snowfall_cm": (0.0, None),
    "wind_direction_10m_deg": (0.0, 360.0),
    "wind_direction_700hpa_deg": (0.0, 360.0),
}


def range_flag(values: dict[str, float | None]) -> str | None:
    """Return a flag naming every out-of-range column, or None when all values pass.

    Missing values (None) are not flagged: they are counted elsewhere as missing.
    """
    bad = []
    for col, (lo, hi) in LIMITS.items():
        v = values.get(col)
        if v is None:
            continue
        if (lo is not None and v < lo) or (hi is not None and v > hi):
            bad.append(col)
    return f"{METHOD_VERSION}: out of range: {', '.join(bad)}" if bad else None
