"""Small readers every web adapter needs: plain text, real dates and real map points out of HTML.

Web pages are written for people, so any field can be missing or odd. These helpers never raise on
bad text: they return None, and the rest of the report is kept.
"""

from __future__ import annotations

import html
import re
from datetime import date

_LONG_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
                "November", "December")
MONTHS = {name: number for number, name in enumerate(_LONG_MONTHS, 1)}
SHORT_MONTHS = {name[:3]: number for name, number in MONTHS.items()}


def html_text(fragment: str) -> str:
    """The readable text of a piece of HTML: scripts and embeds dropped, paragraphs on their own lines."""
    fragment = re.sub(r"(?is)<(script|style|iframe)[^>]*>.*?</\1>", " ", fragment)
    fragment = re.sub(r"(?i)</p>|<br\s*/?>", "\n", fragment)
    return re.sub(r"[ \t]+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def iso_date(year: int | str, month: int | None, day: int | str) -> str | None:
    """'2026-12-02', or None when there is no such day (Feb 31, or a month name nobody knows)."""
    if month is None:
        return None
    try:
        return date(int(year), month, int(day)).isoformat()
    except ValueError:
        return None


def map_point(lat: str, lon: str) -> tuple[float, float] | tuple[None, None]:
    """(lat, lon) in degrees, or (None, None) when the text is not a place on the globe."""
    try:
        y, x = float(lat), float(lon)
    except ValueError:
        return None, None
    return (y, x) if -90 <= y <= 90 and -180 <= x <= 180 else (None, None)
