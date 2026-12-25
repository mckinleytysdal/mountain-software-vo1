"""Simple, visible rules that propose a ``wind_effect`` label from a MIN report (P3-02).

Analogy: a highlighter. Each rule is one colour of pen that marks a phrase
("wind slab", "scoured", "no wind effect") and writes a suggested label in
the margin. A person then reads the marked phrase and accepts, changes or
rejects the suggestion. No rule decides anything on its own.

Two kinds of rule:

- **text rules** look for words in the report's free text (kept only in the
  git-ignored raw file); a word with a negation just before it in the same
  clause ("no wind slab", "didn't see any cornices") does not count;
- **field rules** read the boxes the reporter ticked (stored in
  ``min_submissions.wind_json``), such as ``windAffected``.

Labels follow the observation schema: loaded, scoured, mixed (wind changed
the surface both ways, or we cannot tell which), none_seen.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

NEGATORS = re.compile(r"\b(no|not|never|without|nor|none|neither|lack|absent|zero)\b|n't\b|\bnot any\b")
CLAUSE_BREAK = re.compile(r"[.!?;:\n,]|\bbut\b")
NEGATION_WINDOW_WORDS = 4
QUOTE_MAX = 200


@dataclass(frozen=True)
class Hit:
    rule_id: str
    rule_version: str
    label: str
    quote: str  # at most QUOTE_MAX characters around the match, or the ticked field


@dataclass(frozen=True)
class TextRule:
    rule_id: str
    version: str
    label: str
    pattern: re.Pattern
    description: str
    check_negation: bool = True

    def apply(self, text: str) -> Hit | None:
        """The first match that is not negated, with a short quote around it."""
        for m in self.pattern.finditer(text):
            if self.check_negation and is_negated(text, m.start()):
                continue
            return Hit(self.rule_id, self.version, self.label, quote_around(text, m.start(), m.end()))
        return None


@dataclass(frozen=True)
class FieldRule:
    rule_id: str
    version: str
    label: str
    test: Callable[[dict], str | None]  # returns the field=value that fired, or None
    description: str

    def apply(self, wind: dict) -> Hit | None:
        fired = self.test(wind or {})
        return Hit(self.rule_id, self.version, self.label, f"ticked: {fired}") if fired else None


def is_negated(text: str, start: int) -> bool:
    """A negator within the few words before ``start``, in the same clause."""
    before = text[:start]
    breaks = list(CLAUSE_BREAK.finditer(before))
    clause = before[breaks[-1].end():] if breaks else before
    window = " ".join(clause.split()[-NEGATION_WINDOW_WORDS:])
    return bool(NEGATORS.search(window.lower()))


def quote_around(text: str, start: int, end: int, limit: int = QUOTE_MAX) -> str:
    """The sentence holding the match, cut to ``limit`` characters around it."""
    left = max(text.rfind(c, 0, start) for c in ".!?\n") + 1
    right_candidates = [i for i in (text.find(c, end) for c in ".!?\n") if i != -1]
    right = min(right_candidates) + 1 if right_candidates else len(text)
    s, e = left, right
    if e - s > limit:
        half = (limit - (end - start)) // 2
        s = max(left, start - half)
        e = min(right, s + limit)
    return " ".join(text[s:e].split())[:limit]


def _rx(pattern: str) -> re.Pattern:
    return re.compile(pattern, re.IGNORECASE)


TEXT_RULES: tuple[TextRule, ...] = (
    TextRule("text.wind_slab", "1", "loaded", _rx(r"\bwind[\s-]?slabs?\b"),
             "mentions a wind slab (snow deposited by wind)"),
    TextRule("text.wind_loading", "1", "loaded", _rx(r"\b(?:cross|wind)[\s-]?load(?:ed|ing)?\b"),
             "mentions wind loading or cross-loading"),
    # v2 (P6-02, D80): trip-report prose says "drifted off to sleep" and "my pillow"; those are not snow.
    TextRule("text.deposit_features", "2", "loaded",
             _rx(r"\bcornices?\b|(?<!my )(?<!camp )(?<!inflatable )\bpillow(?:s|ed)?\b"
                 r"|\b(?:snow)?drift(?:s|ed|ing)?\b(?!\s+(?:off|away|apart|along|by|back|out|towards?|to sleep)\b)"),
             "mentions cornices, pillows or drifts (wind-deposited forms)"),
    # v2 (P6-02, D80): "stripped" about clothing ("stripped a layer", "stripped down to a t-shirt") is not snow.
    TextRule("text.scoured", "2", "scoured",
             _rx(r"\b(?:wind[\s-]?)?scour(?:ed|ing)?\b"
                 r"|\bstripped\b(?!\s+(?:off\b|down\b|a\b|my\b|our\b|layers?\b|to (?:my|our|a|t-?shirts?|base)\b))"
                 r"|\bsastrugi\b|\bwind[\s-]?(?:hammered|pressed)\b"),
             "mentions scouring, stripped snow, sastrugi or wind-hammered snow"),
    TextRule("text.wind_affected", "1", "mixed",
             _rx(r"\bwind[\s-]?(?:affect|effect)(?:ed)?\b|\bwind[\s-]?crust(?:ed|s)?\b|\bwind[\s-]?board\b"),
             "mentions wind-affected snow or a wind crust (wind changed the surface; direction unclear)"),
    TextRule("text.no_wind_effect", "1", "none_seen",
             _rx(r"\bno (?:signs? of |evidence of )?wind[\s-]?(?:affect|effect|loading|slabs?|transport|scouring)(?:ed)?\b"
                 r"|\bno signs? of wind\b|\bun(?:affected|touched) by (?:the )?wind\b"),
             "says no wind effect was seen", check_negation=False),
)


def _ticked(wind: dict, key: str, values: tuple[str, ...]) -> str | None:
    v = wind.get(key)
    items = v if isinstance(v, list) else [v]
    hit = [x for x in items if x in values]
    return f"{key}={','.join(hit)}" if hit else None


FIELD_RULES: tuple[FieldRule, ...] = (
    FieldRule("field.wind_affected", "1", "mixed", lambda w: _ticked(w, "quick.snowConditions", ("windAffected",)),
              "ticked 'wind affected' snow conditions"),
    FieldRule("field.lee_start_zone", "1", "loaded",
              lambda w: _ticked(w, "avalanche.windExposure", ("leeSlope", "crossLoadedSlope")),
              "avalanche start zone ticked as a lee or cross-loaded slope"),
    FieldRule("field.no_wind_exposure", "1", "none_seen",
              lambda w: _ticked(w, "avalanche.windExposure", ("noWindExposure",)),
              "avalanche start zone ticked as having no wind exposure"),
    # Data schema 3 (since 2026-10-22, D89)
    FieldRule("field.wind_loading", "1", "loaded", lambda w: _ticked(w, "trip.instability", ("windLoading",)),
              "ticked 'wind loading' as a sign of instability"),
    FieldRule("field.wind_slab_avalanche", "1", "loaded",
              lambda w: f"wind slab avalanche, aspect {', '.join(w['trip.windSlabAspects'])}" if w.get("trip.windSlabAspects") else None,
              "reported an avalanche with the problem ticked as wind slab"),
)

RULES = {r.rule_id: r for r in (*TEXT_RULES, *FIELD_RULES)}


def apply_all(text: str, wind: dict) -> list[Hit]:
    """Every rule that fires on one report, at most one hit per rule."""
    hits = [h for r in TEXT_RULES if (h := r.apply(text or ""))]
    hits += [h for r in FIELD_RULES if (h := r.apply(wind or {}))]
    return hits
