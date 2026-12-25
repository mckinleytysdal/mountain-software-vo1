"""P5-03: every link in the README resolves. Local links must point at files in the repo; web links are only
checked for form (tests never use the network)."""

import re
from pathlib import Path

from mountain_software import db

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


# --- the diagrams and the folder list describe the real repo ----------------------------------

README = (ROOT / "README.md").read_text(encoding="utf-8")
ER = "\n".join(re.findall(r"```mermaid\nerDiagram\n(.*?)```", README, re.S))


def test_er_diagram_matches_the_schema(tmp_path):
    conn = db.connect(tmp_path / "schema.sqlite")
    entities = dict(re.findall(r"^    (\w+) \{\n(.*?)^    \}", ER, re.S | re.M))
    relations = re.findall(r"^    (\w+) (?:\|\||\|o)--o\{ (\w+) :", ER, re.M)
    assert len(entities) >= 8 and len(relations) >= 20
    for parent, child in relations:
        assert parent in {r["table"] for r in conn.execute(f"PRAGMA foreign_key_list({child})")}, f"{child} -> {parent}"
    for table, body in entities.items():
        real = {r["name"]: r for r in conn.execute(f"PRAGMA table_info({table})")}
        foreign = {r["from"] for r in conn.execute(f"PRAGMA foreign_key_list({table})")}
        for kind, name, key in re.findall(r"^        (\w+) (\w+)(?: (PK|FK))?", body, re.M):
            assert name in real and real[name]["type"] == kind, f"{table}.{name} {kind}"
            assert (key == "PK") == bool(real[name]["pk"]), f"{table}.{name} primary key"
            assert key != "FK" or name in foreign, f"{table}.{name} foreign key"


def test_folder_list_names_every_package():
    package = ROOT / "src" / "mountain_software"
    listed = set(re.findall(r"^├── (\w+)/", README, re.M))
    assert listed == {d.name for d in package.iterdir() if (d / "__init__.py").exists()}
    for name in re.findall(r"^[├└]── (\w+\.py)", README, re.M):
        assert (package / name).exists(), name
