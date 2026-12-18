"""All peaks side by side for one as-of time (P4-04).

One row per peak, sorted by region then peak, never by any score: the table
shows where the model data points to more new snow or more hours of wind
able to move snow, next to how old each row's data is. Rows built on data
of very different ages are not like with like, so the age sits in every row
and missing data is marked, not hidden.
"""

from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime

from .summary import summarise

MISSING = "missing"


@dataclass
class CompareRow:
    region_id: str
    peak_id: str
    snowfall_72h_cm: float | None
    transport_hours: int | None
    wind_hours: int
    prevailing_from_deg: float | None
    direction_agreement: float
    data_age_hours: float | None
    official_issued_utc: str | None
    official_url: str | None
    caveats: int
    missing: list[str]

    def as_dict(self) -> dict:
        return asdict(self)


def compare(conn: sqlite3.Connection, as_of: datetime) -> list[CompareRow]:
    rows = []
    for region_id, peak_id in conn.execute("SELECT region_id, peak_id FROM peaks ORDER BY region_id, peak_id"):
        s = summarise(conn, peak_id, as_of)
        f = s.official_forecast or {}
        missing = [name for name, gone in (
            ("weather", s.wind_hours == 0 and not s.snowfall_cm),
            ("data age", s.data_age_hours is None),
            ("official forecast", not f.get("issued_utc")),
            ("exposure results", s.exposure_run is None and s.summit_run is None),
        ) if gone]
        rows.append(CompareRow(
            region_id=region_id, peak_id=peak_id, snowfall_72h_cm=s.snowfall_cm.get("72h"),
            transport_hours=s.hours_above_transport if s.wind_hours else None, wind_hours=s.wind_hours,
            prevailing_from_deg=s.wind_prevailing_from_deg, direction_agreement=s.wind_direction_agreement,
            data_age_hours=s.data_age_hours, official_issued_utc=f.get("issued_utc"), official_url=f.get("url"),
            caveats=len(s.caveats), missing=missing,
        ))
    return rows


def render(rows: list[CompareRow], as_of_utc: str) -> str:
    def v(x, fmt="{}"):
        return MISSING if x is None else fmt.format(x)

    head = (f"{'region':12s} {'peak':16s} {'snow 72h cm':>11s} {'transport h':>11s} {'wind from':>9s} "
            f"{'data age h':>10s} {'official issued (UTC)':21s} caveats")
    lines = [f"peaks side by side as of {as_of_utc} (sorted by region and peak, not ranked)", head, "-" * len(head)]
    for r in rows:
        trans = MISSING if r.transport_hours is None else f"{r.transport_hours}/{r.wind_hours}"
        lines.append(f"{r.region_id:12s} {r.peak_id:16s} {v(r.snowfall_72h_cm, '{:.1f}'):>11s} {trans:>11s} "
                     f"{v(r.prevailing_from_deg, '{:.0f}'):>9s} {v(r.data_age_hours, '{:.1f}'):>10s} "
                     f"{v(r.official_issued_utc):21s} {r.caveats}")
    lines.append("transport h = hours of ridge-top wind above 25 km/h out of the hours known in the last 72 h.")
    lines.append("Model data only. Compare rows only when their data ages are similar. Official forecasts: "
                 "https://avalanche.ca/forecasts")
    return "\n".join(lines)
