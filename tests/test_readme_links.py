"""P5-03: every link in the README resolves. Local links must point at files in the repo; web links are only
checked for form (tests never use the network)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)\)")


def links(path: Path) -> list[str]:
    return LINK.findall(path.read_text(encoding="utf-8"))


def test_readme_has_links_and_screenshots():
    found = links(ROOT / "README.md")
    assert len(found) > 10
    assert {"docs/img/peak-brief.png", "docs/img/peak-charts.png", "docs/img/peak-map.png"} <= set(found)


def test_every_local_readme_link_resolves():
    missing = [t for t in links(ROOT / "README.md")
               if not t.startswith(("http://", "https://", "#")) and not (ROOT / t.split("#")[0]).exists()]
    assert missing == []


def test_web_links_are_https():
    web = [t for t in links(ROOT / "README.md") if "://" in t]
    assert web and all(t.startswith("https://") for t in web)
