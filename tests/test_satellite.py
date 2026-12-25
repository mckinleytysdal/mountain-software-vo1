"""Offline checks for Sentinel-2 windows, changes and the static page."""

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
import rasterio
from PIL import Image

from mountain_software import db
from mountain_software.satellite import page, sentinel as s


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    c.execute("INSERT INTO regions(region_id,name) VALUES('r','Rockies')")
    c.execute("""INSERT INTO peaks(peak_id,name,region_id,summit_lon,summit_lat)
                 VALUES ('a','A & B','r',-117,52), ('none','Missing','r',NULL,NULL)""")
    c.commit()
    yield c
    c.close()


def item(scene="one", day=1, cloud=0, **props):
    return {
        "id": scene, "bbox": [-118, 51, -116, 53],
        "properties": {"datetime": f"2026-04-{day:02d}T18:30:00Z", "proj:epsg": 32611,
                       "eo:cloud_cover": cloud, **props},
        "assets": {band: {"href": f"{scene}/{band}"}
                   for band in ("scl", "green", "red", "blue", "swir16")},
    }


def reader(calls, masks):
    def read(href, bounds, crs, shape):
        calls.append(href)
        scene, band = href.split("/")
        assert crs == "EPSG:32611" and shape == (600, 600)
        assert bounds[2] - bounds[0] == bounds[3] - bounds[1] == 6000
        assert all(x % 10 == 0 for x in bounds)
        if band == "scl":
            return masks.get(scene, np.full(shape, 11, dtype="uint8"))
        return np.full(shape, 1100 if band == "swir16" else 8200, dtype="uint16")
    return read


def collect(conn, tmp_path, items, calls, masks=None, **kwargs):
    return s.collect(conn, search=lambda body: {"features": items},
                     read=reader(calls, masks or {}), raw_dir=tmp_path, **kwargs)


def test_classes_and_mask_priority():
    # Bright snow, dark rock, vegetation, deep shadow, SCL shadow, dim high NDSI.
    green = np.array([.8, .07, .18, .02, .7, .08])
    red = np.array([.7, .08, .06, .01, .8, .09])
    swir = np.array([.1, .1, .3, .001, .1, .01])
    classes = s.classify(green, red, swir, np.array([11, 5, 4, 5, 2, 5]))
    assert classes.dtype == np.uint8
    assert classes.tolist() == [1, 2, 2, 3, 3, 2]
    mask = np.array([0, 1, 3, 6, 8, 9, 10])
    assert not s.classify(np.ones(7), np.ones(7), np.zeros(7), mask).any()
    assert s.classify(np.zeros(1), np.zeros(1), np.zeros(1), np.array([5]))[0] == 3


@pytest.mark.parametrize("baseline,applied,dn", [
    ("05.12", True, 2000), ("04.00", False, 3000), ("03.01", False, 2000),
    ("05.00", None, 3000),
])
def test_boa_shift(baseline, applied, dn):
    props = {"s2:processing_baseline": baseline}
    if applied is not None:
        props["earthsearch:boa_offset_applied"] = applied
    actual = s.reflectance(np.array([dn, 0], dtype="uint16"), props)
    np.testing.assert_allclose(actual, [.2, 0])


def test_cloud_partial_and_low_usable(conn, tmp_path):
    calls = []
    partial = np.full(s.SHAPE, 11, dtype="uint8")
    partial[:61] = 0
    cloudy = np.full(s.SHAPE, 9, dtype="uint8")
    cloudy[:120] = 4
    report = collect(conn, tmp_path, [item("skip", 1, 95.1), item("edge", 2), item("dim", 3, 95)],
                     calls, {"edge": partial, "dim": cloudy})
    assert not report.errors and report.rows_written == 1
    assert calls == ["dim/scl", "edge/scl"]
    row = conn.execute("SELECT * FROM satellite_scenes").fetchone()
    assert row["usable_pct"] == 20
    assert all(row[k] is None for k in ("snow_pct", "bare_pct", "shadow_pct", "class_path", "image_path"))
    assert not collect(conn, tmp_path, [item("dim", 3)], calls).rows_written
    assert len(calls) == 2 and not list(tmp_path.iterdir())


def test_paging_shared_search_and_budget(conn, tmp_path):
    conn.execute("""INSERT INTO peaks(peak_id,name,region_id,summit_lon,summit_lat)
                    VALUES ('b','B','r',-117.1,52.1)""")
    pages = []

    def search(body):
        pages.append(body)
        if "next" in body:
            return {"features": [item("other", 2)]}
        return {"features": [item()], "links": [{"rel": "next", "merge": True, "body": {"next": "x"}}]}

    report = s.collect(conn, search=search, read=reader([], {}), raw_dir=tmp_path,
                       now=datetime(2026, 5, 1, tzinfo=UTC), max_scenes=3)
    assert not report.errors and report.rows_written == 3
    assert len(pages) == 2 and pages[1]["collections"] == ["sentinel-2-l2a"]
    assert pages[0]["datetime"] == "2026-04-21T00:00:00Z/2026-05-01T00:00:00Z"
    assert {tuple(r) for r in conn.execute("SELECT peak_id,scene_id FROM satellite_scenes")} == {
        ("a", "one"), ("a", "other"), ("b", "other")}


def test_best_tile_files_rerun_and_version(conn, tmp_path):
    calls = []
    mask = np.full(s.SHAPE, 11, dtype="uint8")
    mask[:60] = 0
    best = mask.copy()
    best[:30] = 2
    best[60:180] = 8
    items = [item("edge"), item("centre")]
    report = collect(conn, tmp_path, items, calls, {"edge": mask, "centre": best})
    assert report.rows_written == 1 and not report.errors
    assert calls[:2] == ["edge/scl", "centre/scl"] and calls.count("edge/green") == 0
    row = conn.execute("SELECT * FROM satellite_scenes").fetchone()
    assert row["scene_id"] == "centre" and row["usable_pct"] == 75
    assert (row["snow_pct"], row["shadow_pct"], row["bare_pct"]) == (70, 5, 0)
    assert "\\" not in row["image_path"] and not Path(row["image_path"]).is_absolute()
    with Image.open(row["image_path"]) as image:
        assert image.size == (600, 600) and image.mode == "RGB"
    with rasterio.open(row["class_path"]) as src:
        assert src.res == (10, 10) and src.crs.to_epsg() == 32611
        assert src.dtypes == ("uint8",) and src.compression.name == "deflate"
        assert np.bincount(src.read(1).ravel()).tolist() == [90000, 252000, 0, 18000]
    calls.clear()
    assert not collect(conn, tmp_path, items, calls).rows_written and not calls
    conn.execute("UPDATE satellite_scenes SET method_version='earlier'")
    assert collect(conn, tmp_path, items, calls, {"edge": mask, "centre": best}).rows_written == 1
    assert conn.execute("SELECT count(*) FROM satellite_scenes").fetchone()[0] == 1


def test_adjacent_granules_distinct_times(conn, tmp_path):
    items = [item("t1", **{"s2:datatake_id": "pass"}), item("t2", **{"s2:datatake_id": "pass"})]
    items[1]["properties"]["datetime"] = "2026-04-01T18:30:15Z"
    assert collect(conn, tmp_path, items, []).rows_written == 1


def test_interruption_before_last_rename(conn, tmp_path, monkeypatch):
    original = Path.replace

    def interrupt(source, target):
        if target.suffix == ".jpg":
            raise KeyboardInterrupt
        return original(source, target)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", interrupt)
        with pytest.raises(KeyboardInterrupt):
            collect(conn, tmp_path, [item()], [])
    assert not conn.execute("SELECT * FROM satellite_scenes").fetchall()
    assert collect(conn, tmp_path, [item()], []).rows_written == 1


def pair(conn, tmp_path):
    assert collect(conn, tmp_path, [item("old"), item("new", 2)], []).rows_written == 2
    for scene, values in [("old", [1, 2, 2, 3, 0, 1]), ("new", [2, 1, 2, 1, 2, 1])]:
        with rasterio.open(tmp_path / "a" / f"{scene}_class.tif", "r+") as dst:
            dst.write(np.repeat(np.array([values] * 600, dtype="uint8"), 100, axis=1), 1)


def test_change_counts_and_date_limit(conn, tmp_path):
    pair(conn, tmp_path)
    result = s.change(conn, "a")
    assert not result["aspects"]
    assert result["overall"] == dict(pixels=240000, newly_bare_pixels=60000, newly_snow_pixels=60000,
                                     newly_bare_pct=25, newly_snow_pct=25)
    conn.execute("UPDATE satellite_scenes SET acquired_utc='2026-01-01T00:00:00Z' WHERE scene_id='old'")
    assert s.change(conn, "a") is None


def test_change_slope_sectors_and_empty_denominators(conn, tmp_path, monkeypatch):
    pair(conn, tmp_path)
    slope = np.zeros(s.SHAPE)
    slope[:, :100] = 56
    aspect = np.full(s.SHAPE, 359.)
    aspect[:, 100:200] = 90
    monkeypatch.setattr(s, "_terrain", lambda *args: (slope, aspect))
    result = s.change(conn, "a")
    assert result["overall"]["pixels"] == 180000 and not result["overall"]["newly_bare_pixels"]
    assert len(result["aspects"]) == 8
    assert result["aspects"]["N"]["pixels"] == 120000
    assert result["aspects"]["E"]["newly_snow_pct"] == 100
    assert result["aspects"]["W"]["newly_snow_pct"] is None


def test_page_empty_and_rendered(conn, tmp_path):
    out = tmp_path / "site"
    assert page.build(conn, out) is None and not out.exists()
    pair(conn, tmp_path)
    path = page.build(conn, out)
    assert path == out / "snow.html"
    html = path.read_text(encoding="utf-8")
    for term in ("10 m on one morning", "depth", "wind slab", "under cloud or in shadow",
                 "https://avalanche.ca/", "Contains modified Copernicus Sentinel data 2026",
                 "A &amp; B", "days old", "Newly bare", "240,000", "25.0%", "60,000"):
        assert term in html
    assert len(list((out / "snow").glob("*.jpg"))) == 2
    with Image.open(next((out / "snow").glob("*.png"))) as mapped:
        assert mapped.mode == "P" and mapped.size == (600, 600)
    assert "file:" not in html and str(tmp_path) not in html


def test_inclusive_threshold_and_exact_coverage(conn, tmp_path):
    green, swir = s.reflectance(np.array([7000, 3000]), {})
    assert s.classify(np.array([green]), np.array([green]), np.array([swir]), np.array([11]))[0] == 1
    mask = np.full(s.SHAPE, 8, dtype="uint8")
    mask[:60] = 0
    mask[60:240] = 11
    report = collect(conn, tmp_path, [item()], [], {"one": mask})
    assert not report.errors and report.rows_written == 1
    row = conn.execute("SELECT * FROM satellite_scenes").fetchone()
    assert row["usable_pct"] == 30 and row["snow_pct"] == 30
    assert page.build(conn, tmp_path / "single").is_file()


def test_rasterio_range_fallback_and_retry(monkeypatch):
    import requests
    from rasterio.io import MemoryFile
    from rasterio.transform import from_origin

    with MemoryFile() as mem:
        with mem.open(driver="GTiff", width=2, height=2, count=1, dtype="uint8",
                      transform=from_origin(500000, 5800000, 20, 20), crs="EPSG:32611") as dst:
            dst.write(np.array([[2, 4], [5, 11]], dtype="uint8"), 1)
        data = mem.read()
    original = rasterio.open
    url = "https://sentinel-cogs.s3.us-west-2.amazonaws.com/example.tif"
    calls = []

    def blocked(path, **kwargs):
        if path == "/vsicurl/" + url:
            raise rasterio.errors.RasterioIOError("SEC_E_NO_CREDENTIALS")
        assert path == "band.tif" and "opener" in kwargs
        return original(path, **kwargs)

    def request(session, method, href, **kwargs):
        assert method == "GET" and href == url and kwargs["timeout"] > 0
        assert session.headers["User-Agent"] == s.USER_AGENT
        calls.append(kwargs["headers"]["Range"])
        if len(calls) == 1:
            raise requests.Timeout()
        response = requests.Response()
        response.status_code = 206
        response.headers["Content-Range"] = f"bytes 0-{len(data) - 1}/{len(data)}"
        response._content = data
        response._content_consumed = True
        return response

    monkeypatch.setattr(rasterio, "open", blocked)
    monkeypatch.setattr(requests.Session, "request", request)
    result = s._read(url, (499990, 5799960, 500040, 5800000), "EPSG:32611", (4, 5))
    assert calls == ["bytes=0-65535"] * 2
    assert result.tolist() == [[0, 2, 2, 4, 4]] * 2 + [[0, 5, 5, 11, 11]] * 2


def test_haze_is_masked_and_not_called_bare_ground():
    """Bright in green and in short-wave infrared: thin cloud SCL missed. Limestone is darker and stays bare."""
    import numpy as np

    from mountain_software.satellite import sentinel as s

    green, red, swir = (np.array([v], "float32") for v in ([0.60, 0.28, 0.80], [0.60, 0.30, 0.80], [0.45, 0.30, 0.10]))
    assert s.classify(green, red, swir, np.array([[5, 5, 11]], "uint8")).tolist() == [[0, 2, 1]]
