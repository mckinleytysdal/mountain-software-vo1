"""P2-01: Avalanche Canada forecasts and areas. No network: trimmed real fixtures plus hand-made cases.

The fixtures in tests/fixtures/avcan/ were captured on McKinley's PC on 2026-12-18 with
scripts/capture_avcan_fixtures.py: the 3 study-area polygons and their products, stripped to
ids, link, owner, issue time, valid time, time zone and title.
"""

import copy
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

from fake_avcan import FakeAvcan, load
from mountain_software import cli
from mountain_software.avcan import areas as ar
from mountain_software.avcan import forecasts as fc
from mountain_software.avcan.client import PRODUCTS_URL, AvcanError, fetch_and_save
from mountain_software.routes import DEFAULT_MANIFEST, load_all

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 18, 1, 0, tzinfo=UTC)
EXPECTED = {  # docs/avalanche-canada-api.md, titles checked 2026-12-03 and again 2026-12-18
    "athabasca": "Brazeau-Churchill-Cirrus-Wilson-Fryatt-Icefields-Maligne-Marmot-Miette Lake-Pyramid",
    "victoria_north": "Banff-East Side 93N-Field-Kootenay-Lake Louise-Little Yoho-LLSA-Sunshine-West Side 93N",
    "sir_douglas": "Bow Valley-Highwood Pass-North 40-Spray - KLakes",
}


ROUTES_DIR = Path(__file__).resolve().parents[1] / "data/routes"


@pytest.fixture
def real_peaks(conn, tmp_path):
    """The real manifest's three study peaks and summit grids (no GPX needed for the grids)."""
    from core_manifest import core_manifest

    load_all(conn, core_manifest(tmp_path), routes_dir=ROUTES_DIR)
    return conn


def runs(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM source_runs ORDER BY run_id")]


# ------------------------------------------------------------ point in polygon (pure)

SQUARE = [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]
HOLE = [[4, 4], [6, 4], [6, 6], [4, 6], [4, 4]]


@pytest.mark.parametrize(
    ("lon", "lat", "inside"),
    [(5, 5, False), (2, 2, True), (11, 5, False), (-1, 5, False), (5, 11, False), (9.99, 9.99, True)],
)
def test_point_in_polygon_with_a_hole(lon, lat, inside):
    assert ar.point_in_polygon(lon, lat, [SQUARE, HOLE]) is inside


def test_multipolygon_and_unknown_geometry():
    far = [[20, 20], [30, 20], [30, 30], [20, 30], [20, 20]]
    geom = {"type": "MultiPolygon", "coordinates": [[SQUARE], [far]]}
    assert ar.point_in_geometry(25, 25, geom) and ar.point_in_geometry(1, 1, geom)
    assert not ar.point_in_geometry(15, 15, geom)
    assert not ar.point_in_geometry(1, 1, {"type": "Point", "coordinates": [1, 1]})


def test_majority_area_and_ties():
    areas = {(0, 0): "a", (0, 1): "b", (0, 2): "b", (0, 3): None}
    assert ar.majority_area([(0, 0), (0, 1), (0, 2), (0, 3)], lambda la, lo: areas[(la, lo)]) == ("b", 2)
    # Tie: the summit's own area wins.
    assert ar.majority_area([(0, 0), (0, 1)], lambda la, lo: areas[(la, lo)]) == ("a", 1)
    # Summit outside everything, tie between others: smaller id wins.
    assert ar.majority_area([(0, 3), (0, 2), (0, 0)], lambda la, lo: areas[(la, lo)]) == ("a", 1)
    assert ar.majority_area([(0, 3)], lambda la, lo: areas[(la, lo)]) == (None, 0)


# ------------------------------------------------------------ parsing


def test_times_become_utc_z_and_bad_times_fail():
    assert fc.to_utc_z("2026-12-17T22:30:00.000Z") == "2026-12-17T22:30:00Z"
    assert fc.to_utc_z("2026-12-17T16:00:00-07:00") == "2026-12-17T23:00:00Z"
    for bad in ("2026-12-17T22:30:00", "", None, "17/12/2026"):
        with pytest.raises((ValueError, TypeError)):
            fc.to_utc_z(bad)


def test_real_fixture_products_parse():
    rows = fc.parse_products(load("products.json"))
    assert len(rows) == 3
    for f in rows:
        assert f.date_issued_utc.endswith("Z") and f.valid_until_utc.endswith("Z")
        assert f.valid_until_utc > f.date_issued_utc
        assert f.url.startswith("https://avalanche.ca/forecasts/")
        assert f.product_id.endswith(f.area_id)
    assert {f.title for f in rows} == set(EXPECTED.values())


def test_products_with_bad_fields_are_rejected():
    good = load("products.json")[0]
    no_area = copy.deepcopy(good)
    no_area["area"] = {}
    backwards = copy.deepcopy(good)
    backwards["report"]["validUntil"] = "2020-01-01T00:00:00Z"
    for bad in (no_area, backwards):
        with pytest.raises(ValueError):
            fc.parse_products([bad])
    other = copy.deepcopy(good)
    other["type"] = "specialproduct"
    assert fc.parse_products([other]) == []
    with pytest.raises(ValueError):
        fc.parse_products({"not": "a list"})


def test_fixtures_hold_no_forecast_text_ratings_or_names():
    text = "".join((ROOT / "tests/fixtures/avcan" / n).read_text(encoding="utf-8") for n in ("products.json", "metadata.json"))
    for word in ("highlights", "summaries", "dangerRatings", "problems", "terrainAndTravelAdvice", "message",
                 "notifications", "media", "forecaster", "confidence"):
        assert word not in text, word


# ------------------------------------------------------------ collect, store, map


def test_each_peak_maps_to_its_documented_area(real_peaks, tmp_path):
    report = fc.collect(real_peaks, FakeAvcan(), tmp_path / "raw", now=NOW)
    assert report.areas == 3 and report.forecasts == 3
    rows = {r["peak_id"]: r for r in fc.current_for_peaks(real_peaks, "2026-12-18T01:00:00Z")}
    assert {p: r["area_title"] for p, r in rows.items()} == EXPECTED
    m = {r["peak_id"]: dict(r) for r in real_peaks.execute("SELECT * FROM peak_forecast_areas")}
    assert all(r["points_total"] == 49 for r in m.values())
    assert m["athabasca"]["summit_inside"] == 1 and m["victoria_north"]["summit_inside"] == 1
    # Sir Douglas's summit point is just outside the Kananaskis area (BC side of the divide);
    # its summit grid still falls mostly inside it.
    assert m["sir_douglas"]["summit_inside"] == 0
    assert m["sir_douglas"]["points_inside"] > 0


def test_issue_and_valid_times_are_separate_utc_fields(real_peaks, tmp_path):
    fc.collect(real_peaks, FakeAvcan(), tmp_path / "raw", now=NOW)
    for r in real_peaks.execute("SELECT date_issued_utc, valid_until_utc FROM avcan_forecasts"):
        assert r[0].endswith("Z") and r[1].endswith("Z") and r[1] > r[0]


def test_rerun_adds_no_duplicate_rows(real_peaks, tmp_path):
    fc.collect(real_peaks, FakeAvcan(), tmp_path / "raw", now=NOW)
    fc.collect(real_peaks, FakeAvcan(), tmp_path / "raw", now=NOW.replace(hour=2))
    counts = [real_peaks.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("avcan_areas", "avcan_forecasts", "peak_forecast_areas")]
    assert counts == [3, 3, 3]
    assert [r["status"] for r in runs(real_peaks)] == ["ok", "ok"]


def test_a_new_forecast_is_a_new_row_and_becomes_current(real_peaks, tmp_path):
    fc.collect(real_peaks, FakeAvcan(), tmp_path / "raw", now=NOW)
    newer = load("products.json")
    for p in newer:
        p["report"]["dateIssued"] = "2026-12-19T00:00:00Z"
        p["report"]["validUntil"] = "2026-12-20T00:00:00Z"
    fc.collect(real_peaks, FakeAvcan({PRODUCTS_URL: newer}), tmp_path / "raw", now=NOW.replace(day=19))
    assert real_peaks.execute("SELECT COUNT(*) FROM avcan_forecasts").fetchone()[0] == 6
    # As of 18 Dec the newer one did not exist yet: no look-ahead.
    old = {r["peak_id"]: r for r in fc.current_for_peaks(real_peaks, "2026-12-18T12:00:00Z")}
    new = {r["peak_id"]: r for r in fc.current_for_peaks(real_peaks, "2026-12-19T06:00:00Z")}
    assert all(r["date_issued_utc"] < "2026-12-19" for r in old.values())
    assert all(r["date_issued_utc"] == "2026-12-19T00:00:00Z" for r in new.values())


def test_raw_responses_are_saved_byte_for_byte(real_peaks, tmp_path):
    fc.collect(real_peaks, FakeAvcan(), tmp_path / "raw", now=NOW)
    saved = sorted(p.name for p in (tmp_path / "raw").iterdir())
    assert saved == ["areas_20261218T010000Z.json", "metadata_20261218T010000Z.json", "products_20261218T010000Z.json"]
    assert (tmp_path / "raw" / saved[2]).read_bytes() == (ROOT / "tests/fixtures/avcan/products.json").read_bytes()


def test_not_json_is_an_error_with_the_raw_body_kept(tmp_path):
    with pytest.raises(AvcanError, match="not JSON"):
        fetch_and_save(lambda url: b"<html>maintenance</html>", "https://x", "products", tmp_path, NOW)
    assert (tmp_path / "products_20261218T010000Z.json").read_bytes() == b"<html>maintenance</html>"


def test_failed_fetch_writes_one_failed_run(real_peaks, tmp_path):
    with pytest.raises(TimeoutError):
        fc.collect(real_peaks, FakeAvcan(fail={PRODUCTS_URL}), tmp_path / "raw", now=NOW)
    (r,) = runs(real_peaks)
    assert r["source_id"] == "avcan_forecasts" and r["status"] == "failed"


def test_peak_outside_every_area_is_unmapped_and_noted(conn, tmp_path):
    conn.execute("INSERT INTO regions (region_id, name) VALUES ('far', 'Far')")
    conn.execute("INSERT INTO peaks (peak_id, name, region_id) VALUES ('nowhere', 'Nowhere', 'far')")
    conn.execute(
        "INSERT INTO peak_points (peak_id, point_id, ring, ring_m, lat, lon, method_version) VALUES ('nowhere', 0, 0, 0, 45.0, -100.0, 't')"
    )
    report = fc.collect(conn, FakeAvcan(), tmp_path / "raw", now=NOW)
    assert report.peaks == {"nowhere": None}
    assert "nowhere" in report.notes[0]
    assert conn.execute("SELECT COUNT(*) FROM peak_forecast_areas").fetchone()[0] == 0


# ------------------------------------------------------------ CLI and repo rules


def test_cli_prints_area_and_link_per_peak(tmp_path, capsys, monkeypatch):
    from mountain_software.avcan import client

    db_path = tmp_path / "m.sqlite"
    assert cli.main(["--db", str(db_path), "routes", "load"]) == 0
    monkeypatch.setattr(client, "http_fetch", FakeAvcan())
    assert cli.main(["--db", str(db_path), "avcan", "forecasts", "--raw-dir", str(tmp_path / "raw")]) == 0
    out = capsys.readouterr().out
    assert "3 areas, 3 forecasts stored" in out
    assert "https://avalanche.ca/forecasts/" in out
    assert "summit point itself is outside this area" in out  # Sir Douglas


def test_raw_avcan_folder_is_ignored_and_only_fixtures_are_tracked():
    assert subprocess.run(["git", "check-ignore", "-q", "data/raw/avcan/products.json"], cwd=ROOT).returncode == 0
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.splitlines()
    assert not [f for f in tracked if "avcan" in f.lower() and f.endswith(".json") and not f.startswith("tests/fixtures/avcan/")]
