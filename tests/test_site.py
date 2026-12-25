"""P6-09: the start page and one page per peak. Synthetic DEM, fake weather, no network."""

import json
import re
import sqlite3

import numpy as np

from mountain_software import cli
from mountain_software.exposure import index as ex
from mountain_software.viewer import site
from mountain_software.viewer import topo_map as tm
from test_catalogue import loaded  # noqa: F401  (pytest fixture)
from test_topo_map import AS_OF, LOW, hills  # noqa: F401  (pytest fixture)


def on_disk(conn, tmp_path):
    path = tmp_path / "m.sqlite"
    conn.commit()
    with sqlite3.connect(path) as out:
        conn.backup(out)
    return path


def data_of(html: str) -> dict:
    return json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S).group(1))


def test_top_aspect_is_the_aspect_with_the_largest_share_not_the_most_cells():
    aspect = np.r_[np.full(1000, 90.0), np.full(100, 350.0), np.full(10, 180.0), np.full(5, np.nan)]
    rank = np.r_[np.full(300, 0.9), np.full(700, 0.1), np.full(60, 0.85), np.full(40, 0.5), np.full(10, 1.0), np.full(5, 1.0)]
    # East has the most cells in the top fifth, but only 30% of its ground; south has too little ground to count.
    assert tm.top_aspect(aspect, rank) == {"name": "N", "share": 0.6}
    assert tm.top_aspect(aspect, np.full(aspect.size, np.nan)) is None


def test_site_lists_every_peak_and_links_those_with_a_map(hills, tmp_path):  # noqa: F811
    hills.execute("UPDATE peaks SET name = '</script><b>Cone' WHERE peak_id = 'cone_peak'")
    cols = [r[1] for r in hills.execute("PRAGMA table_info(peaks)")]
    hills.execute(f"INSERT INTO peaks ({', '.join(cols)}) SELECT "
                  + ", ".join({"peak_id": "'bare_peak'", "name": "'Bare Peak'"}.get(c, c) for c in cols)
                  + " FROM peaks WHERE peak_id = 'cone_peak'")
    placed = hills.execute("SELECT COUNT(*) FROM peaks WHERE summit_lat IS NOT NULL").fetchone()[0]
    out = tmp_path / "site"
    rows = site.build(on_disk(hills, tmp_path), out, AS_OF, LOW)
    assert len(rows) == placed == 2
    page = (out / "index.html").read_text(encoding="utf-8")
    d = data_of(page)
    assert "__DATA__" not in page and "<b>Cone" not in page and d["as_of"] == "2026-10-16T06:00:00Z"
    cone = next(p for p in d["peaks"] if p["id"] == "cone_peak")
    assert cone["name"] == "</script><b>Cone" and cone["page"] == "peaks/cone_peak.html"
    assert [w["name"] for w in cone["windows"]] == ["Last 72 h", "Next 24 h", "24 to 48 h"]
    assert cone["windows"][0]["aspect"]["name"] in tm.ASPECTS
    assert data_of((out / cone["page"]).read_text(encoding="utf-8"))["home"] == "../index.html"
    others = [p for p in d["peaks"] if p["id"] != "cone_peak"]
    assert all(p["page"] is None and "mountain terrain compute" in p["why"] for p in others)


def test_site_shows_the_required_context():
    page = site.TEMPLATE.read_text(encoding="utf-8")
    for words in ("not a hazard rating", "official Avalanche Canada forecast", "Newest weather model run", "(forecast)", "hours ago"):
        assert words in page
    assert re.findall(r"unpkg\.com/maplibre-gl@([\d.]+)/", page) == ["5.24.2", "5.24.2"] and page.count('integrity="sha384-') == 2


def test_near_ground_hours_are_counted(hills):  # noqa: F811
    args = (hills, "cone_peak", AS_OF, LOW)
    assert tm.build(*args)["windows"][1]["near_ground_hours"] == 0
    hills.execute("UPDATE forecast_snapshots SET geopotential_height_700hpa_m = -50")
    w = tm.build(*args)["windows"][1]
    assert w["near_ground_hours"] == w["hours_used"] == 24


def test_cli_builds_the_site(hills, tmp_path, capsys):  # noqa: F811
    db = on_disk(hills, tmp_path)
    out = tmp_path / "site"
    assert cli.main(["--db", str(db), "site", "build", "--as-of", "2026-10-16T06", "--peak", "cone_peak", "--out", str(out)]) == 0
    assert "1 of 1 peaks have a map" in capsys.readouterr().out and (out / "peaks" / "cone_peak.html").exists()
    assert cli.main(["--db", str(db), "site", "build", "--peak", "nowhere", "--out", str(out)]) == 1
    assert ex.M1_VERSION in (out / "index.html").read_text(encoding="utf-8")
