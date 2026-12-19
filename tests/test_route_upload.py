"""P3-03: add a route from an uploaded GPX file. Synthetic tracks only (tests/gpx_factory.py)."""

import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

from gpx_factory import gpx_from_points, straight_line_points
from mountain_software import db
from mountain_software import route_upload as ru
from mountain_software.routes import DEFAULT_MANIFEST, load_manifest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def manifest(tmp_path):
    """A copy of the real manifest in a temporary routes folder (its GPX files are absent there)."""
    routes = tmp_path / "routes"
    routes.mkdir()
    shutil.copy(ROOT / DEFAULT_MANIFEST, routes / "manifest.toml")
    shutil.copytree(ROOT / "data/peaks", tmp_path / "peaks")  # the catalogue the manifest reads (D77)
    return routes / "manifest.toml"


def track(length_m=3000.0, climb=0.2, lat0=51.40) -> bytes:
    return gpx_from_points(straight_line_points(length_m, 20.0, lat0=lat0, climb_per_m=climb)).encode("utf-8")


def add(manifest, data, conn=None, **kw):
    args = dict(name="Test Ridge", region_id="lake_louise", source_kind="third_party", source="Test club",
                terms_note="Test track, do not redistribute.", manifest_path=manifest, conn=conn, today="2026-12-18")
    return ru.add_route(data, **{**args, **kw})


def test_upload_saves_appends_and_loads(manifest, tmp_path):
    conn = db.connect(tmp_path / "m.sqlite")
    r = add(manifest, track(), conn, peak_id="victoria_north", route_shape="out_and_back")
    assert r.route_id == "test_ridge"
    assert r.file == manifest.parent / "third_party" / f"test_ridge_{r.sha256[:8]}.gpx" and r.file.exists()
    entry = next(e for e in load_manifest(manifest)["routes"] if e["route_id"] == "test_ridge")
    assert entry["committed_to_repo"] is False and entry["redistribution_allowed"] is False
    assert entry["file"] == f"third_party/test_ridge_{r.sha256[:8]}.gpx" and entry["peak_id"] == "victoria_north"
    assert r.processed.distance_m == pytest.approx(3000, rel=0.02)
    assert r.processed.gain_gpx_m == pytest.approx(600, rel=0.05)
    n = conn.execute("SELECT COUNT(*) FROM route_points WHERE route_id = 'test_ridge'").fetchone()[0]
    assert n == len(r.processed.route_points) > 10
    (sha,) = conn.execute("SELECT file_sha256 FROM route_sources WHERE route_id = 'test_ridge'").fetchone()
    assert sha == r.sha256


def test_own_upload_goes_to_own_folder(manifest):
    r = add(manifest, track(), source_kind="own", source="My watch")
    assert r.file.parent == manifest.parent / "own"


def test_same_file_twice_is_refused(manifest, tmp_path):
    conn = db.connect(tmp_path / "m.sqlite")
    data = track()
    add(manifest, data, conn)
    before = manifest.read_bytes()
    with pytest.raises(ru.UploadError, match="same SHA-256"):
        add(manifest, data, conn, name="Another Name")
    assert manifest.read_bytes() == before
    # Also refused without a database: the saved file itself is fingerprinted.
    with pytest.raises(ru.UploadError, match="already loaded as route 'test_ridge'"):
        add(manifest, data, None, name="Third Name")


@pytest.mark.parametrize(
    ("data", "kw", "message"),
    [
        (b"<gpx>not really", {}, "could not be read as a GPX track"),
        (None, {"region_id": "moon"}, "unknown region"),
        (None, {"peak_id": "k2"}, "unknown peak"),
        (None, {"name": "North Victoria"}, "already in the manifest"),
        (None, {"source_kind": "borrowed"}, "source must be"),
        (None, {"route_shape": "spiral"}, "route shape"),
        (None, {"terms_note": " "}, "terms note is required"),
    ],
)
def test_bad_uploads_change_nothing(manifest, data, kw, message):
    before = manifest.read_bytes()
    with pytest.raises(ru.UploadError, match=message):
        add(manifest, data or track(), **kw)
    assert manifest.read_bytes() == before
    assert not (manifest.parent / "third_party").exists()


def test_manifest_failure_rolls_back(manifest, monkeypatch):
    before = manifest.read_bytes()
    calls = {"n": 0}
    real = ru.load_manifest

    def flaky(path):
        calls["n"] += 1
        if calls["n"] == 2:  # the check after appending
            raise ValueError("simulated")
        return real(path)

    monkeypatch.setattr(ru, "load_manifest", flaky)
    with pytest.raises(ru.UploadError, match="nothing was added"):
        add(manifest, track())
    assert manifest.read_bytes() == before
    assert list((manifest.parent / "third_party").iterdir()) == []


def test_text_with_quotes_round_trips_in_the_manifest(manifest):
    add(manifest, track(), name='Ridge "north"', source='Club \\ "A"', terms_note="é note")
    entry = next(e for e in tomllib.loads(manifest.read_text(encoding="utf-8"))["routes"] if e["route_id"] == "ridge_north")
    assert entry["name"] == 'Ridge "north"' and entry["source"] == 'Club \\ "A"' and entry["terms_note"] == "é note"


def test_upload_folders_are_git_ignored():
    for path in ("data/routes/third_party/x_12345678.gpx", "data/routes/own/x_12345678.gpx"):
        assert subprocess.run(["git", "check-ignore", "-q", path], cwd=ROOT).returncode == 0, path
