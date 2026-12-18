"""Plain-language conditions brief from a conditions summary (P4-02). Templates only, no LLM.

Analogy: a guide's radio report read off a checklist. Each line has a fixed
form ("about 18 cm of new snow in 72 h"), picked by simple thresholds, and
each line names where its number came from, so anyone can check it. Nothing
is invented and nothing is left unexplained: a missing number becomes a
sentence saying it is missing.

Every brief ends with the official Avalanche Canada forecast (or a line saying
none was found, with the general link) and the statement that this is relative
exposure to potential wind loading, not a hazard rating.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from .summary import ConditionsSummary

METHOD_VERSION = "brief-v1"
AVCAN = "https://avalanche.ca/forecasts"
COMPASS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


@dataclass(frozen=True)
class BriefThresholds:
    snow_trace_cm: float = 1.0  # 72 h model snowfall below this: "almost no new snow"
    snow_notable_cm: float = 10.0  # at or above: "notable new snow"
    transport_hours_notable: int = 12  # hours above the transport threshold in 72 h
    direction_agreement_min: float = 0.5  # below: "direction varied"
    warming_max_c: float = 0.0  # summit-height maximum above this: warming sentence
    stale_hours: float = 36.0


@dataclass(frozen=True)
class Evidence:
    source: str
    time: str | None
    value: str


@dataclass
class Sentence:
    text: str
    evidence: list[Evidence]
    kind: str


@dataclass
class Brief:
    peak_id: str
    as_of_utc: str
    sentences: list[Sentence]
    method_version: str = METHOD_VERSION
    thresholds: dict = field(default_factory=dict)
    summary_method_version: str = ""

    @property
    def markdown(self) -> str:
        """The paragraph with numbered evidence markers, then the evidence list."""
        out, notes, n = [], [], 0
        for s in self.sentences:
            marks = []
            for e in s.evidence:
                n += 1
                marks.append(f"[{n}]")
                notes.append(f"{n}. {e.source}" + (f", {e.time}" if e.time else "") + f": {e.value}")
            out.append(f"{s.text} {''.join(marks)}")
        head = f"**Conditions brief: {self.peak_id}, as of {self.as_of_utc}**"
        tail = f"_{self.method_version}, from {self.summary_method_version}; thresholds {self.thresholds}_"
        return "\n\n".join([head, " ".join(out), "Evidence:\n" + "\n".join(notes), tail])

    def as_dict(self) -> dict:
        return {**asdict(self), "markdown": self.markdown}


def compass(deg: float) -> str:
    return COMPASS[int(((deg % 360) + 22.5) // 45) % 8]


def _weather_source(s: ConditionsSummary) -> tuple[str, str | None]:
    if s.newest_run_utc:
        return f"HRDPS model, newest run used {s.newest_run_utc} ({s.data_age_hours:.0f} h old), cell {s.cell_id}", s.newest_run_utc
    return f"HRDPS stitched archive (issue time unknown), cell {s.cell_id}", None


def _snow(s: ConditionsSummary, t: BriefThresholds) -> Sentence:
    src, when = _weather_source(s)
    s72, s24 = s.snowfall_cm.get("72h"), s.snowfall_cm.get("24h")
    if s72 is None:
        return Sentence("No model snowfall was known for the last 72 h at this time.",
                        [Evidence("conditions summary", s.as_of_utc, "0 hours of snowfall known")], "gap")
    ev = [Evidence(src, when, f"72 h {s72} cm, 24 h {s24} cm, 7 d {s.snowfall_cm.get('7d')} cm")]
    if s72 < t.snow_trace_cm:
        return Sentence(f"The model shows almost no new snow in the last 72 h ({s72} cm).", ev, "snow_none")
    if s72 < t.snow_notable_cm:
        return Sentence(f"The model shows a little new snow: about {s72:.0f} cm in the last 72 h, "
                        f"{s24:.0f} cm of it in the last 24 h.", ev, "snow_little")
    return Sentence(f"The model shows notable new snow: about {s72:.0f} cm in the last 72 h, "
                    f"{s24:.0f} cm of it in the last 24 h.", ev, "snow_notable")


def _wind(s: ConditionsSummary, t: BriefThresholds) -> Sentence:
    src, when = _weather_source(s)
    if s.wind_max_kmh is None:
        return Sentence("No ridge-top wind was known for the last 72 h at this time.",
                        [Evidence("conditions summary", s.as_of_utc, "0 hours of 700 hPa wind known")], "gap")
    ev = [Evidence(src + ", 700 hPa wind", when,
                   f"max {s.wind_max_kmh} km/h, mean {s.wind_mean_kmh} km/h, {s.hours_above_transport} of "
                   f"{s.wind_hours} h above {s.transport_threshold_kmh:.0f} km/h, from {s.wind_prevailing_from_deg} deg "
                   f"(agreement {s.wind_direction_agreement})")]
    if s.wind_prevailing_from_deg is not None and s.wind_direction_agreement >= t.direction_agreement_min:
        direction = f"mostly from the {compass(s.wind_prevailing_from_deg)} (about {s.wind_prevailing_from_deg:.0f}°)"
    else:
        direction = "from varying directions"
    if s.hours_above_transport < t.transport_hours_notable:
        return Sentence(f"Ridge-top wind stayed mostly below the {s.transport_threshold_kmh:.0f} km/h level at which "
                        f"wind starts to move snow ({s.hours_above_transport} of the last {s.wind_hours} h above it, "
                        f"max {s.wind_max_kmh:.0f} km/h).", ev, "wind_light")
    snow72 = s.snowfall_cm.get("72h") or 0.0
    supply = ("with fresh snow available to move" if snow72 >= t.snow_notable_cm
              else "with little fresh snow to move")
    return Sentence(f"Ridge-top wind was above the {s.transport_threshold_kmh:.0f} km/h level at which wind starts to "
                    f"move snow for {s.hours_above_transport} of the last {s.wind_hours} h, {direction}, "
                    f"max {s.wind_max_kmh:.0f} km/h, {supply}.", ev, "wind_transport")


def _temperature(s: ConditionsSummary, t: BriefThresholds) -> Sentence:
    src, when = _weather_source(s)
    if s.temp_max_c is None:
        return Sentence("No summit-height temperature could be estimated.",
                        [Evidence("conditions summary", s.as_of_utc, "2 m or 700 hPa temperature missing")], "gap")
    ev = [Evidence(src + ", 2 m and 700 hPa temperature at summit height", when,
                   f"{s.temp_min_c} to {s.temp_max_c} °C at {s.summit_elev_m:.0f} m")]
    if s.temp_max_c > t.warming_max_c:
        return Sentence(f"Summit-height temperature rose above freezing (to about {s.temp_max_c:.0f} °C, low "
                        f"{s.temp_min_c:.0f} °C), so warming may have changed the snow surface.", ev, "warming")
    return Sentence(f"Summit-height temperature stayed below freezing ({s.temp_min_c:.0f} to {s.temp_max_c:.0f} °C).",
                    ev, "cold")


def _summit_exposure(s: ConditionsSummary) -> Sentence:
    """P5-04: a peak without a route speaks for its summit grid (points ranked within the grid)."""
    r = s.summit_run
    where = ", ".join(
        f"{compass(p['aspect_deg'])}-facing at about {p['elev_m']:.0f} m" if p["aspect_deg"] is not None and p["elev_m"] is not None
        else f"point {p['point_id']}" for p in s.summit_points[:3])
    return Sentence(f"In the stored exposure run for the {s.peak_id} summit grid, the points where the aspect rule (B0) "
                    f"and the terrain index (M1) both rank highest for relative exposure to potential wind loading are "
                    f"{where}.",
                    [Evidence(f"summit-grid exposure run {r['peak_id']}", r["as_of_utc"],
                              "; ".join(f"point {p['point_id']} ({p['elev_m']} m, aspect {p['aspect_deg']}°): "
                                        f"M1 {p['m1_relative']}, B0 {p['b0_relative']}" for p in s.summit_points))],
                    "exposure")


def _exposure(s: ConditionsSummary) -> Sentence:
    if not s.exposure_run and s.summit_run and s.summit_points:
        return _summit_exposure(s)
    if not s.exposure_run:
        return Sentence("No exposure run (aspect rule B0 and terrain index M1) is stored for this peak's routes at "
                        "this time.", [Evidence("exposure_scores", s.as_of_utc, "no run ending by this time")], "gap")
    r = s.exposure_run
    kms = ", ".join(f"{p['km_along']:.1f}" for p in s.top_points)
    return Sentence(f"In the stored exposure run for {r['route_id']}, the points where the aspect rule (B0) and the "
                    f"terrain index (M1) both rank highest for relative exposure to potential wind loading are near "
                    f"km {kms} along the route.",
                    [Evidence(f"exposure run {r['route_id']}", r["as_of_utc"],
                              "; ".join(f"km {p['km_along']}: M1 {p['m1_relative']}, B0 {p['b0_relative']}"
                                        for p in s.top_points))], "exposure")


def _data(s: ConditionsSummary, t: BriefThresholds) -> Sentence:
    if s.wind_hours == 0 and not s.snowfall_cm:
        age = "No model weather was known for this peak at this time."
    elif s.data_age_hours is None:
        age = "The age of the model data is unknown (stitched archive values only)."
    elif s.data_age_hours > t.stale_hours:
        age = f"The newest model run used is {s.data_age_hours:.0f} h old, older than {t.stale_hours:.0f} h."
    else:
        age = f"The newest model run used is {s.data_age_hours:.0f} h old."
    if s.caveats:
        age += f" Limits to keep in mind: {len(s.caveats)} (listed in the evidence)."
    return Sentence(age, [Evidence("conditions summary", s.as_of_utc,
                                   "; ".join(s.caveats) if s.caveats else "no caveats")], "data")


def _official(s: ConditionsSummary) -> Sentence:
    f = s.official_forecast
    if f and f.get("issued_utc"):
        state = "" if f["valid_at_as_of"] else " (it had expired by this time)"
        return Sentence(f"Read the official Avalanche Canada forecast for {f['area_title']}, issued {f['issued_utc']} "
                        f"by {f['owner']}{state}: {f['url']}",
                        [Evidence("Avalanche Canada", f["issued_utc"], f["url"])], "official")
    return Sentence(f"No official forecast found for this peak at this time; see {AVCAN}",
                    [Evidence("Avalanche Canada", None, AVCAN)], "official_missing")


def render_brief(s: ConditionsSummary, thresholds: BriefThresholds | None = None) -> Brief:
    t = thresholds or BriefThresholds()
    sentences = [_snow(s, t), _wind(s, t), _temperature(s, t), _exposure(s), _data(s, t), _official(s)]
    sentences.append(Sentence(
        "This brief describes relative exposure to potential wind loading from model data and research output. "
        "It is not a hazard rating, not an official warning and not a verified observation.",
        [Evidence("method", None, f"{METHOD_VERSION} templates from {s.method_version}")], "disclaimer"))
    return Brief(peak_id=s.peak_id, as_of_utc=s.as_of_utc, sentences=sentences, thresholds=asdict(t),
                 summary_method_version=s.method_version)
