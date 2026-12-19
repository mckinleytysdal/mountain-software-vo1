"""Which websites the crawler may read (P6-01, D78). Data: ``data/sources/web_sources.toml``."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_REGISTRY = Path("data/sources/web_sources.toml")
MIN_DELAY_S = 5.0


class NotAllowed(RuntimeError):
    """The source is not cleared for crawling."""


@dataclass(frozen=True)
class Source:
    source_id: str
    name: str
    base_url: str
    adapter: str
    allowed: bool
    terms_checked: str
    terms_url: str
    robots: str
    terms_summary: str
    crawl_delay_s: float
    ai_extraction: bool

    @property
    def delay_s(self) -> float:
        return max(MIN_DELAY_S, float(self.crawl_delay_s))


def load_sources(path: Path = DEFAULT_REGISTRY) -> dict[str, Source]:
    with open(path, "rb") as fh:
        data = tomllib.load(fh)
    out: dict[str, Source] = {}
    for s in data.get("sources", []):
        src = Source(
            source_id=s["source_id"], name=s["name"], base_url=s["base_url"].rstrip("/"), adapter=s.get("adapter", ""),
            allowed=bool(s.get("allowed", False)), terms_checked=str(s.get("terms_checked", "")),
            terms_url=s.get("terms_url", ""), robots=s.get("robots", ""), terms_summary=s.get("terms_summary", ""),
            crawl_delay_s=float(s.get("crawl_delay_s", 10)), ai_extraction=bool(s.get("ai_extraction", False)),
        )
        if src.source_id in out:
            raise ValueError(f"duplicate source_id {src.source_id}")
        if not src.source_id.startswith("web_"):
            raise ValueError(f"{src.source_id}: web source ids start with 'web_'")
        out[src.source_id] = src
    return out


def require_allowed(src: Source) -> Source:
    """Return the source, or raise :class:`NotAllowed` with the reason."""
    if not src.allowed:
        raise NotAllowed(f"{src.source_id} is not cleared for crawling: {src.terms_summary}")
    if not src.terms_checked.strip():
        raise NotAllowed(f"{src.source_id}: no terms_checked date; read its terms and robots.txt first")
    if not src.adapter:
        raise NotAllowed(f"{src.source_id}: allowed, but no adapter is built yet")
    return src
