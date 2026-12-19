"""P5-05: the 11,000ers catalogue. Offline: fake CGNDB answers and synthetic DEM grids."""

import tomllib
from pathlib import Path

import numpy as np
import pytest

from mountain_software.catalogue import elevenk as ek
from mountain_software.routes import load_manifest, merge_peak_lists

ROOT = Path(__file__).resolve().parents[1]
CATALOGUE = ROOT / "data/peaks/11000ers.toml"


def item(name, lat, lon, code="MTN", ident="X", prov="48"):
    return {"id": ident, "name": name, "latitude": lat, "longitude": lon, "concise": {"code": code},
            "province": {"code": prov}}


@pytest.mark.parametrize(("name", "pid"), [
    ("Mount Victoria (North)", "victoria_north"), ("Mount Athabasca", "athabasca"),
    ("Edward Peak (Lyell II)", "edward_peak_lyell_ii"), ("Mount Goodsir — North Tower", "goodsir_north_tower"),
    ("Stutfield — Northeast Peak (NE2)", "stutfield_northeast_peak_ne2"), ("The Helmet", "the_helmet")])
def test_peak_ids(name, pid):
    assert ek.peak_id(name) == pid


@pytest.mark.parametrize(("name", "query", "part"), [
    ("Edward Peak (Lyell II)", "Edward Peak", None), ("Mount Victoria (South)", "Mount Victoria", "Main Summit"),
    ("Mount Victoria (North)", "Mount Victoria", "North"), ("Mount Bryce — Main Summit", "Mount Bryce", "Main Summit"),
    ("Mount Goodsir — Centre Peak", "Mount Goodsir", "Centre Peak"), ("Mount Forbes", "Mount Forbes", None)])
def test_cgndb_names(name, query, part):
    assert ek.cgndb_name(name) == (query, part)


def test_pick_point_merges_border_duplicates_and_ignores_others():
    items = [item("Mount Joffre", 50.5283, -115.2069, ident="B"), item("Mount Joffre", 50.5283, -115.2069, ident="A", prov="59"),
             item("Mount Joffre Creek", 50.5, -115.2), item("Mount Joffre", 50.5, -115.2, code="UNP"),
             item("Mount Joffre", 49.0, -125.0)]
    assert ek.pick_point(items, "Mount Joffre")["id"] == "A"
    assert ek.pick_point(items[2:4], "Mount Joffre") is None


def test_pick_point_refuses_two_different_summits():
    with pytest.raises(ValueError, match="2 different CGNDB summit points"):
        ek.pick_point([item("Snow Dome", 52.18, -117.31), item("Snow Dome", 52.5, -117.0)], "Snow Dome")


def test_high_point_within_radius_and_nearest_on_ties():
    z = np.zeros((41, 41))
    z[20, 23] = 100.0  # 90 m east of the centre at 30 m cells
    z[20, 40] = 500.0  # 600 m east: outside 300 m
    hp = ek.high_point(z, 30.0, 20.0, 20.0, 300.0)
    assert (hp.drow, hp.dcol, hp.elev_m) == (0, 3, 100.0) and hp.dist_m == pytest.approx(90.0)
    assert ek.high_point(z, 30.0, 20.0, 20.0, 1000.0).elev_m == 500.0
    flat = np.ones((5, 5))
    assert (ek.high_point(flat, 30.0, 2.0, 2.0, 60.0).drow, ek.high_point(flat, 30.0, 2.0, 2.0, 60.0).dcol) == (0, 0)
    assert ek.high_point(np.full((3, 3), np.nan), 30.0, 1.0, 1.0, 60.0) is None


NAMES = ["Mount Athabasca", "Mount Victoria (South)", "Mount Victoria (North)", "Mount Goodsir — South Tower",
         "Mount Goodsir — North Tower", "Crown Peak", "Mount Sir Douglas"]
POINTS = {"Mount Athabasca": (52.18, -117.20), "Mount Victoria": (51.377, -116.307),
          "Mount Goodsir": (51.207, -116.404), "Mount Sir Douglas": (50.7225, -115.3389)}


def fake_lookup(name):
    return [item(name, *POINTS[name])] if name in POINTS else []


def test_build_places_main_summits_only_and_assigns_regions():
    rows = {r.name: r for r in ek.build(NAMES, fake_lookup, lambda lat, lon: (lat + 0.001, lon, 3400.0, 111.0, False))}
    assert rows["Mount Victoria (South)"].summit_lat == pytest.approx(51.378)
    assert rows["Mount Victoria (South)"].snap_m == 111.0
    assert rows["Mount Victoria (North)"].needs_summit_point and rows["Mount Victoria (North)"].summit_lat is None
    assert rows["Mount Goodsir — North Tower"].needs_summit_point
    assert "no CGNDB summit" in rows["Crown Peak"].note and rows["Crown Peak"].region_id is None
    assert rows["Mount Athabasca"].region_id == "icefield" and rows["Mount Sir Douglas"].region_id == "burstall"
    assert rows["Mount Goodsir — South Tower"].region_id == "goodsir"
    assert rows["Mount Victoria (North)"].region_id == "lake_louise"  # from its sibling
    assert [r.order for r in rows.values()] == list(range(1, len(NAMES) + 1))


def test_build_flags_doubtful_points():
    rows = ek.build(["Mount Athabasca"], fake_lookup, lambda lat, lon: (lat, lon, 3100.0, 280.0, True))
    assert any("higher ground" in f for f in rows[0].flags) and any("well under 11,000 ft" in f for f in rows[0].flags)
    assert ek.build(["Mount Athabasca"], fake_lookup, lambda lat, lon: None)[0].flags == ["outside DEM"]


def test_toml_round_trip_and_manifest_merge(tmp_path):
    rows = ek.build(NAMES, fake_lookup, lambda lat, lon: (lat, lon, 3400.0, 50.0, False))
    (tmp_path / "list.toml").write_text(ek.to_toml(rows, "test list", "2026-12-18"), encoding="utf-8")
    parsed = tomllib.loads((tmp_path / "list.toml").read_text(encoding="utf-8"))
    assert len(parsed["peaks"]) == len(NAMES) and parsed["catalogue"]["method_version"] == ek.METHOD_VERSION
    manifest = {"peak_lists": ["list.toml"], "regions": [{"region_id": "icefield", "name": "mine"}],
                "peaks": [{"peak_id": "athabasca", "name": "Mine", "region_id": "icefield", "summit_lat": 1.0,
                           "summit_lon": 2.0, "summit_source": "manifest"}]}
    merge_peak_lists(manifest, tmp_path)
    by_id = {p["peak_id"]: p for p in manifest["peaks"]}
    assert by_id["athabasca"]["name"] == "Mine"  # the manifest's own entry wins
    assert [r["name"] for r in manifest["regions"] if r["region_id"] == "icefield"] == ["mine"]
    assert {"victoria_south", "goodsir_south_tower", "sir_douglas"} <= set(by_id)
    assert {p["peak_id"] for p in manifest["unplaced_peaks"]} == {"victoria_north", "goodsir_north_tower", "crown_peak"}


# ------------------------------------------------------------ the committed catalogue


def test_committed_catalogue_has_every_listed_peak():
    data = tomllib.loads(CATALOGUE.read_text(encoding="utf-8"))
    peaks = data["peaks"]
    assert len(peaks) == 58 and len({p["peak_id"] for p in peaks}) == 58
    assert [p["list_order"] for p in peaks] == list(range(1, 59))
    assert data["catalogue"]["retrieved"] and "rockies11000ers.com" in data["catalogue"]["list_source"]
    for p in peaks:
        if p.get("needs_summit_point"):
            assert "summit_lat" not in p and p["notes"], p["peak_id"]
            continue
        assert ek.in_box(p["summit_lat"], p["summit_lon"]), p["peak_id"]
        assert p["summit_source"].startswith("CGNDB ") and p["region_id"], p["peak_id"]
        # A 30 m DEM reads sharp summits low, so the check is 3,000 m, not 3,353 m; lower ones are flagged.
        assert p["published_elev_m"] > 3000, p["peak_id"]
        if p["published_elev_m"] < ek.FEET_11000_M - 150:
            assert any("well under 11,000 ft" in f for f in p["flags"]), p["peak_id"]


def test_manifest_loads_the_catalogue():
    m = load_manifest(ROOT / "data/routes/manifest.toml")
    ids = {p["peak_id"] for p in m["peaks"]}
    assert len(ids) == 52 and {"athabasca", "victoria_north", "sir_douglas", "robson", "clemenceau"} <= ids
    assert next(p for p in m["peaks"] if p["peak_id"] == "victoria_north")["summit_source"].startswith("Highest point of McKinley")
    assert len(m["unplaced_peaks"]) == 6


def test_status_names_the_unplaced_peaks(tmp_path, capsys):
    from mountain_software import cli

    assert cli.main(["--db", str(tmp_path / "m.sqlite"), "status"]) == 0
    out = capsys.readouterr().out
    assert "listed peaks not loaded (6)" in out and "crown_peak" in out
