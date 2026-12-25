"""Full-range HRDPS grids (P6-14). No network: small synthetic GRIB stand-ins and a fake mailbox."""

from datetime import UTC, datetime

import numpy as np
import pytest

from mountain_software import db
from mountain_software.weather import hrdps_grid as hg

ISSUE = datetime(2026, 12, 25, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 25, 6, tzinfo=UTC)
SHAPE = (30, 20)
CRS = "EPSG:3979"


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.sqlite")
    yield c
    c.close()


@pytest.fixture(autouse=True)
def fake_crop(monkeypatch):
    from rasterio.crs import CRS as C

    def crop(data: bytes):
        return np.full(SHAPE, float(data.decode()), "float32"), C.from_epsg(3979).to_wkt(), (2500.0, 0, -1.5e6, 0, -2500.0, 6e5)

    monkeypatch.setattr(hg, "crop", crop)


@pytest.fixture(autouse=True)
def plenty_of_disk(monkeypatch):
    """The real free space of the PC running the tests must not decide their result."""
    import shutil
    from types import SimpleNamespace

    monkeypatch.setattr(shutil, "disk_usage", lambda path: SimpleNamespace(total=2e12, used=1e12, free=1e12))


def body(post, host="https://dd1.weather.gc.ca/"):
    return f"20261225030000.1 {host} {post.url.split('weather.gc.ca/')[1]}".encode()


class Box:
    def __init__(self, bodies):
        self.cards, self.acked, self.closed = list(enumerate(bodies)), [], False

    def take(self, n):
        out, self.cards = self.cards[:n], self.cards[n:]
        return out

    def done(self, tag):
        self.acked.append(tag)

    def wait(self, s):
        pass

    def close(self):
        self.closed = True


def value(url):
    return b"250" if "WDIR" in url else b"12.34"


def test_announcement_is_read_and_strangers_are_refused():
    post = hg.direct_posts(ISSUE, [12])[0]
    got = hg.parse_message(body(post))
    assert (got.issue, got.lead, got.field) == (ISSUE, 12, "WIND_ISBL_0850")
    assert hg.parse_message(body(post, "https://weather.gc.ca.evil.test/")) is None
    assert hg.parse_message(body(post, "http://dd1.weather.gc.ca/")) is None
    assert hg.parse_message(b"nonsense") is None
    assert hg.parse_url(post.url.replace("WIND_ISBL_0850", "ALBDO_Sfc")) is None


def test_an_hour_is_stored_once_all_fields_are_there(conn, tmp_path):
    posts = hg.direct_posts(ISSUE, [12])
    box = Box([body(p) for p in posts[:-1]])
    rep = hg.collect(conn, raw_dir=tmp_path / "raw", mailbox=box, get=value, clock=lambda: NOW)
    assert rep.rows_written == 0 and not rep.errors and box.closed
    assert sorted(box.acked) == list(range(len(posts) - 1))
    rep = hg.collect(conn, raw_dir=tmp_path / "raw", mailbox=Box([body(posts[-1])]), get=value, clock=lambda: NOW)
    assert rep.rows_written == 1
    row = conn.execute("SELECT * FROM hrdps_grids").fetchone()
    assert row["valid_time_utc"] == "2026-12-25T12:00:00Z" and row["n_fields"] == len(hg.FIELDS)
    fields, crs, tr = hg.read_hour(row["raw_path"])
    assert set(fields) == set(hg.FIELDS)
    assert fields["WIND_ISBL_0700"][0, 0] == pytest.approx(12.3, abs=0.06)
    assert crs.to_epsg() == 3979 and tr.a == 2500
    assert not list((tmp_path / "raw").rglob("*.npz"))


def test_repeated_announcements_change_nothing(conn, tmp_path):
    posts = hg.direct_posts(ISSUE, [12])
    asked = []

    def get(url):
        asked.append(url)
        return value(url)

    for _ in range(2):
        box = Box([body(p) for p in [*posts, posts[-1]]])
        hg.collect(conn, raw_dir=tmp_path / "raw", mailbox=box, get=get, clock=lambda: NOW)
        assert len(box.acked) == len(posts) + 1
    assert not list((tmp_path / "raw").rglob("parts_*"))
    assert len(asked) == len(posts)
    assert conn.execute("SELECT COUNT(*) FROM hrdps_grids").fetchone()[0] == 1


def test_one_missing_file_is_reported_and_the_rest_goes_on(conn, tmp_path):
    def get(url):
        if "TMP_AGL-2m" in url and "PT001H" in url:
            raise OSError("404")
        return value(url)

    rep = hg.fetch_run(conn, ISSUE, [0, 1, 2], raw_dir=tmp_path / "raw", get=get, now=NOW)
    assert rep.rows_written == 2 and len(rep.errors) == 1 and "+1 h TMP_AGL-2m" in rep.errors[0]
    assert [r[0] for r in conn.execute("SELECT n_fields FROM hrdps_grids ORDER BY lead_hour")] == [32, 34]


def test_no_new_grids_when_the_drive_is_nearly_full(tmp_path):
    with pytest.raises(OSError, match="GB free"):
        hg.check_space(tmp_path, min_free_gb=1e6)


def test_missing_values_survive_packing():
    a = np.array([[1.26, np.nan, 9999.0]], "float32")
    q = hg.pack(a, "WIND_AGL-10m")
    assert q.tolist() == [[13, hg.NODATA, 32767]]


def test_wind_at_height_averages_across_north_and_never_extrapolates():
    fields = {}
    for i, p in enumerate(hg.LEVELS):
        fields[f"HGT_ISBL_{p:04d}"] = np.full((1, 1), 1500.0 + 500 * i, "float32")
        fields[f"WIND_ISBL_{p:04d}"] = np.full((1, 1), 10.0, "float32")
        fields[f"WDIR_ISBL_{p:04d}"] = np.full((1, 1), 350.0 if i % 2 == 0 else 10.0, "float32")
    speed, frm = hg.wind_at_height(fields, 1750.0)
    assert min(frm[0, 0], 360 - frm[0, 0]) < 0.01 and speed[0, 0] == pytest.approx(9.85, abs=0.01)
    assert np.isnan(hg.wind_at_height(fields, 1400.0)[0]).all()
    assert np.isnan(hg.wind_at_height(fields, 4600.0)[0]).all()


def test_range_page_needs_a_run_and_then_shows_it(conn, tmp_path):
    from mountain_software.viewer import range_page

    assert range_page.build(conn, tmp_path / "site") is None
    hg.fetch_run(conn, ISSUE, range(0, 13), raw_dir=tmp_path / "raw", get=value, now=NOW)
    page = range_page.build(conn, tmp_path / "site").read_text(encoding="utf-8")
    assert "2026-12-25T00:00:00Z" in page and "avalanche.ca" in page and "not an observation" in page
    assert "Environment and Climate Change Canada" in page


def test_cell_index_marks_points_outside():
    from rasterio import Affine
    from rasterio.crs import CRS as C

    r, c = hg.cell_index(C.from_epsg(4326), Affine(1, 0, -120, 0, -1, 54), (5, 7), [-119.5, -100], [53.5, 50.0])
    assert r.tolist() == [0, -1] and c.tolist() == [0, -1]
