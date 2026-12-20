"""Facts from a report's text (P6-01, D78): the P3-02 phrase rules, plus which peak.

Each fact keeps the rule, its label (loaded, scoured, mixed, none_seen) and a quote of at most
200 characters. The peak, in order of preference:

1. ``quote``: a catalogue peak named inside the quote ("cornices on the NE ridge of Temple");
2. ``title``: a peak named in the report's title or location line;
3. ``nearest``: the nearest summit within ``NEAREST_M`` of the report's map point;
4. none.

Peak names are matched case-sensitively as whole words, with and without "Mount"/"Mt."
("Mount Temple", "Mt. Temple", "Temple"). A short name shared by two peaks ("Victoria")
goes to the one nearer the report's point. A name followed by a feature word ("Brazeau
Range", "Columbia Icefield") or after "Lake" names that feature, not the peak (v2).
"""

from __future__ import annotations

import math
import re
import sqlite3
from dataclasses import dataclass

from ..labels.rules import TEXT_RULES

METHOD_VERSION = "web-facts-v2"
# v2 (P6-02, D80): a peak's name followed by a feature word is that feature, not the peak
# ("Brazeau Range", "Columbia Icefield", "Athabasca Glacier", "Robson Provincial Park").
FEATURE_WORDS = ("Range", "Ranges", "Lake", "Lakes", "Icefield", "Icefields", "Creek", "River", "Pass", "Glacier",
                 "Valley", "Hut", "Group", "Falls", "Meadow", "Meadows", "Trail", "Campground", "Crossing",
                 "Provincial", "Park", "Parkway", "Highway", "Lodge", "Basin", "Station", "Junction", "Hostel",
                 "Canyon", "Brook")
FEATURE_AFTER = r"(?![ \t]+(?:" + "|".join(FEATURE_WORDS) + r")\b)"
FEATURE_BEFORE = r"(?<!Lake )(?<!Grand )(?<!Grande )"
NEAREST_M = 5000.0
# Short forms too generic to stand alone as a peak name.
GENERIC = {"Twin", "Peak", "Mountain", "Tower", "Dome", "Snow", "The", "North", "South", "West"}


@dataclass(frozen=True)
class Fact:
    rule_id: str
    rule_version: str
    label: str
    quote: str
    peak_id: str | None
    peak_how: str | None
    peak_distance_m: float | None


def _dist(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6_371_008.8 * math.asin(math.sqrt(a))


def name_variants(name: str) -> list[str]:
    """'Mount Victoria (North)' -> ['Mount Victoria (North)', 'Mount Victoria', 'Mt. Victoria', 'Mt Victoria', 'Victoria']."""
    out = [name]
    base = re.sub(r"\s*\(.*?\)\s*$", "", name)
    base = re.sub(r"\s+—\s+.*$", "", base)
    out.append(base)
    m = re.match(r"^Mount (.+)$", base)
    if m:
        short = m.group(1)
        out += [f"Mt. {short}", f"Mt {short}"]
        if short not in GENERIC and len(short) >= 4:
            out.append(short)
    elif base.split()[-1] in ("Peak", "Mountain") and base.split()[0] not in GENERIC and len(base.split()[0]) >= 4:
        out.append(base.split()[0])  # 'Hungabee Mountain' -> 'Hungabee'
    seen, uniq = set(), []
    for v in out:
        if v not in seen:
            seen.add(v)
            uniq.append(v)
    return uniq


@dataclass(frozen=True)
class PeakRef:
    peak_id: str
    lat: float | None
    lon: float | None
    pattern: re.Pattern


def peak_refs(conn: sqlite3.Connection) -> list[PeakRef]:
    refs = []
    for peak_id, name, lat, lon in conn.execute("SELECT peak_id, name, summit_lat, summit_lon FROM peaks ORDER BY peak_id"):
        alts = sorted(name_variants(name), key=len, reverse=True)
        pat = re.compile(FEATURE_BEFORE + r"(?<![\w-])(?:" + "|".join(re.escape(a) for a in alts) + r")(?![\w-])"
                         + FEATURE_AFTER)
        refs.append(PeakRef(peak_id, lat, lon, pat))
    return refs


def _named(refs: list[PeakRef], text: str, lat: float | None, lon: float | None) -> str | None:
    hits = [r for r in refs if r.pattern.search(text or "")]
    if not hits:
        return None
    if len(hits) > 1 and lat is not None and lon is not None:
        hits.sort(key=lambda r: _dist(lat, lon, r.lat, r.lon) if r.lat is not None else math.inf)
    return hits[0].peak_id


def named(refs: list[PeakRef], text: str, lat: float | None = None, lon: float | None = None) -> str | None:
    """The catalogue peak named in ``text`` (the nearer one when two share a short name), else None."""
    return _named(refs, text, lat, lon)


def _nearest(refs: list[PeakRef], lat: float | None, lon: float | None) -> tuple[str | None, float | None]:
    if lat is None or lon is None:
        return None, None
    best = min(((r, _dist(lat, lon, r.lat, r.lon)) for r in refs if r.lat is not None), key=lambda x: x[1], default=None)
    if best is None or best[1] > NEAREST_M:
        return None, None
    return best[0].peak_id, best[1]


def extract(refs: list[PeakRef], text: str, title: str = "", location: str = "",
            lat: float | None = None, lon: float | None = None) -> list[Fact]:
    """Every text rule that fires once on the report, with its peak."""
    out = []
    by_id = {r.peak_id: r for r in refs}
    for rule in TEXT_RULES:
        hit = rule.apply(text or "")
        if hit is None:
            continue
        how, peak = "quote", _named(refs, hit.quote, lat, lon)
        if peak is None:
            how, peak = "title", _named(refs, f"{title}\n{location}", lat, lon)
        dist = None
        if peak is None:
            peak, dist = _nearest(refs, lat, lon)
            how = "nearest" if peak else None
        elif lat is not None and by_id[peak].lat is not None:
            dist = _dist(lat, lon, by_id[peak].lat, by_id[peak].lon)
        out.append(Fact(hit.rule_id, hit.rule_version, hit.label, hit.quote, peak, how,
                        None if dist is None else round(dist)))
    return out
