"""P2-02: Mountain Information Network reports. No network.

tests/fixtures/avcan/min_list.json was captured on McKinley's PC on 2026-12-18 from the December
2025 window and put in the shape of the current endpoint on 2026-12-24 (D89): 6 reports near the
study peaks, 2 far away, with synthetic ids and handles, no titles, free text, user ids or photo
links. The data schema 3 report below is made up.
"""

import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from fake_avcan import FakeAvcan
from mountain_software import cli
from mountain_software.avcan import min as mn
from mountain_software.avcan.client import AvcanError
from mountain_software.labels import candidates as lc
from mountain_software.routes import DEFAULT_MANIFEST, load_all

NOW = datetime(2026, 12, 18, 1, tzinfo=UTC)
DEC = (date(2025, 12, 1), date(2025, 12, 31))
EXPECTED_REGIONS = {
    "fixture-0001": "burstall", "fixture-0002": "burstall", "fixture-0004": "burstall",
    "fixture-0003": "lake_louise", "fixture-0005": "lake_louise", "fixture-0006": "icefield",
}


ROUTES_DIR = Path(__file__).resolve().parents[1] / "data/routes"


@pytest.fixture
def real(conn, tmp_path):
    from core_manifest import core_manifest

    load_all(conn, core_manifest(tmp_path), routes_dir=ROUTES_DIR)
    return conn


def empty_page(url):
    return {"items": []}


def trip(**kw):
    """A made-up report in data schema 3 (since 2026-10-22): a day without a time, tick boxes, avalanches as a list."""
    return {"submissionID": "trip-1", "username": "fixture-user-9", "title": "Made-up trip", "date": "2026-12-20",
            "submissionDatetime": "2026-12-21T01:30:00Z", "schemaVersions": {"dataSchemaId": "data_3.0.0"},
            "location": {"latitude": 50.72, "longitude": -115.24}, "sawAvalanche": "yes", "imageCount": 2,
            "instability": ["windLoading", "newSnow"], "comments": "Private words about the day.",
            "avalanches": [{"problem": "windSlab", "aspect": ["NE", "E"], "elevation": "alpine"},
                           {"problem": "stormSlab", "aspect": ["S"]}], **kw}


def collect_trip(conn, tmp_path, item, **kw):
    api = FakeAvcan()
    api.min_list = lambda url: {"items": [item]}
    return mn.collect(conn, api, date(2026, 12, 18), date(2026, 12, 25), tmp_path / "raw", now=NOW, **kw)


def stored(conn):
    return {r["submission_id"]: dict(r) for r in conn.execute("SELECT * FROM min_submissions")}


# ------------------------------------------------------------ windows (pure)


def test_ninety_days_is_three_windows():
    w = mn.date_windows(date(2026, 1, 1), date(2026, 3, 31))
    assert len(w) == 3
    assert [(b - a).days + 1 for a, b in w] == [31, 31, 28]
    assert w[0][0] == date(2026, 1, 1) and w[-1][1] == date(2026, 3, 31)
    assert all(w[i][1].toordinal() + 1 == w[i + 1][0].toordinal() for i in range(2))  # no gap, no overlap


@pytest.mark.parametrize(("days", "n"), [(1, 1), (31, 1), (32, 2), (62, 2), (63, 3)])
def test_window_counts(days, n):
    start = date(2026, 1, 1)
    assert len(mn.date_windows(start, date.fromordinal(start.toordinal() + days - 1))) == n


def test_backwards_range_is_an_error():
    with pytest.raises(ValueError):
        mn.date_windows(date(2026, 2, 1), date(2026, 1, 1))


# ------------------------------------------------------------ requests


def test_ninety_day_range_makes_three_list_requests(real, tmp_path):
    api = FakeAvcan()
    api.min_list = empty_page
    report = mn.collect(real, api, date(2026, 1, 1), date(2026, 3, 31), tmp_path / "raw", now=NOW)
    assert len(api.min_list_calls) == 3 == report.requests
    assert "fromdate=2026-01-01&todate=2026-01-31" in api.min_list_calls[0]
    assert "fromdate=2026-03-04&todate=2026-03-31" in api.min_list_calls[2]


@pytest.mark.parametrize(("since", "until", "status"), [
    (date(2026, 12, 18), date(2026, 12, 25), "failed"),  # what went unnoticed from October to December 2026
    (date(2026, 12, 24), date(2026, 12, 25), "ok"),  # two quiet days can happen
    (date(2026, 7, 1), date(2026, 7, 31), "ok"),  # so can July
])
def test_an_empty_winter_week_is_an_error_not_a_quiet_week(real, tmp_path, since, until, status):
    api = FakeAvcan()
    api.min_list = empty_page
    report = mn.collect(real, api, since, until, tmp_path / "raw", now=NOW)
    assert real.execute("SELECT status FROM source_runs").fetchone()[0] == status
    assert bool(report.errors) == (status != "ok")


def test_another_answer_shape_stops_the_collection(real, tmp_path):
    api = FakeAvcan()
    api.min_list = lambda url: {"totalPages": 0, "items": {"data": []}}  # the shape of the old endpoint
    with pytest.raises(AvcanError, match="may have changed"):
        mn.collect(real, api, *DEC, tmp_path / "raw", now=NOW)


# ------------------------------------------------------------ filtering and storing


def test_outside_reports_are_dropped_and_inside_keep_region(real, tmp_path):
    report = mn.collect(real, FakeAvcan(), *DEC, tmp_path / "raw", now=NOW)
    rows = stored(real)
    assert {k: v["region_id"] for k, v in rows.items()} == EXPECTED_REGIONS
    assert report.seen == 8 and report.kept == 6 and report.rows_written == 6


def test_observed_and_published_times_are_separate(real, tmp_path):
    mn.collect(real, FakeAvcan(), *DEC, tmp_path / "raw", now=NOW)
    r = stored(real)["fixture-0001"]
    assert r["observed_utc"] == "2025-12-29T07:00:00Z"
    assert r["published_utc"] == "2025-12-30T03:31:17Z"
    for row in stored(real).values():
        assert row["observed_utc"].endswith("Z") and row["published_utc"].endswith("Z")
        assert row["published_utc"] >= row["observed_utc"]


def test_wind_fields_link_and_handle_are_stored_but_no_text(real, tmp_path):
    mn.collect(real, FakeAvcan(), *DEC, tmp_path / "raw", now=NOW)
    r = stored(real)["fixture-0001"]
    assert json.loads(r["wind_json"]) == {
        "quick.weather": ["windy"], "quick.snowConditions": ["crusty", "windAffected"],
        "snowpack.siteAspect": ["W"], "snowpack.surfaceConditions": ["crust"],
    }
    assert r["url"] == "https://avalanche.ca/mountain-information-network/submissions/fixture-0001"
    assert r["author"] == "fixture-user-1"
    assert r["obs_types"] == "quick,snowpack"
    assert set(r) == {
        "submission_id", "observed_utc", "published_utc", "lat", "lon", "region_id", "title", "url", "author",
        "obs_types", "wind_json", "image_count", "raw_path", "fetched_utc", "method_version",
    }


def test_wind_fields_keep_only_the_whitelist():
    obs = {
        "quick": {"comment": "long free text", "weather": ["windy"], "ridingQuality": "amazing"},
        "weather": {"windSpeed": "windSpeedStrong", "windDirection": "SW", "comment": "x", "minTemp": -20},
        "avalanche": {"windExposure": "leeSlope", "startZoneAspect": "NE", "comment": "y"},
        "incident": {"comment": "z"},
    }
    assert mn.wind_fields(obs) == {
        "quick.weather": ["windy"], "weather.windSpeed": "windSpeedStrong", "weather.windDirection": "SW",
        "avalanche.windExposure": "leeSlope", "avalanche.startZoneAspect": "NE",
    }


def test_schema_3_trip_report(real, tmp_path):
    assert collect_trip(real, tmp_path, trip()).rows_written == 1
    r = stored(real)["trip-1"]
    assert (r["observed_utc"], r["published_utc"]) == ("2026-12-20T19:00:00Z", "2026-12-21T01:30:00Z")
    assert r["region_id"] == "burstall" and r["obs_types"] == "avalanche,trip_report"
    assert json.loads(r["wind_json"]) == {"trip.instability": ["windLoading", "newSnow"], "trip.windSlabAspects": ["E", "NE"]}
    assert "Private words" not in json.dumps(r)


def test_schema_3_posted_before_noon_is_not_observed_after_it_was_posted(real, tmp_path):
    collect_trip(real, tmp_path, trip(submissionDatetime="2026-12-20T17:05:00Z"))
    r = stored(real)["trip-1"]
    assert r["observed_utc"] == r["published_utc"] == "2026-12-20T17:05:00Z"


def test_an_edited_report_is_written_again(real, tmp_path):
    collect_trip(real, tmp_path, trip())
    assert collect_trip(real, tmp_path, trip()).rows_written == 0
    assert collect_trip(real, tmp_path, trip(instability=["none"], avalanches=[])).rows_written == 1
    assert json.loads(stored(real)["trip-1"]["wind_json"]) == {"trip.instability": ["none"]}


def test_schema_3_reports_propose_labels_from_boxes_and_text(real, tmp_path):
    collect_trip(real, tmp_path, trip(comments="We found a wind slab below the ridge."))
    lc.propose(real, NOW)
    rows = {r["rule_id"]: (r["proposed_wind_effect"], r["evidence_quote"]) for r in real.execute("SELECT * FROM label_candidates")}
    assert rows["field.wind_loading"] == ("loaded", "ticked: trip.instability=windLoading")
    assert rows["field.wind_slab_avalanche"] == ("loaded", "ticked: wind slab avalanche, aspect E, NE")
    assert rows["text.wind_slab"][1] == "We found a wind slab below the ridge."


def test_rerun_adds_no_rows_unless_refreshed(real, tmp_path):
    api = FakeAvcan()
    mn.collect(real, api, *DEC, tmp_path / "raw", now=NOW)
    first = len(api.calls)
    report = mn.collect(real, api, *DEC, tmp_path / "raw", now=NOW)
    assert len(stored(real)) == 6
    assert report.rows_written == 0 and report.unchanged == 6 and len(api.calls) - first == 1
    refreshed = mn.collect(real, api, *DEC, tmp_path / "raw", now=NOW, refresh=True)
    assert refreshed.rows_written == 6 and len(stored(real)) == 6


def test_raw_detail_files_are_kept_in_the_raw_folder(real, tmp_path):
    mn.collect(real, FakeAvcan(), *DEC, tmp_path / "raw", now=NOW)
    names = sorted(p.name for p in (tmp_path / "raw").iterdir())
    assert "submission_fixture-0001.json" in names
    assert any(n.startswith("list_2025-12-01_2025-12-31_2026") for n in names)
    assert stored(real)["fixture-0001"]["raw_path"].endswith("submission_fixture-0001.json")


def test_one_run_row_per_call(real, tmp_path):
    mn.collect(real, FakeAvcan(), *DEC, tmp_path / "raw", now=NOW)
    rows = real.execute("SELECT source_id, status, rows_written FROM source_runs").fetchall()
    assert [tuple(r) for r in rows] == [("avcan_min", "ok", 6)]


def test_nothing_loaded_means_no_requests(conn, tmp_path):
    api = FakeAvcan()
    report = mn.collect(conn, api, *DEC, tmp_path / "raw", now=NOW)
    assert api.calls == [] and "nothing to match" in report.notes[0]


def test_region_boxes_are_padded_by_10_km(real):
    boxes = mn.region_boxes(real)
    assert set(boxes) == {"burstall", "icefield", "lake_louise"}
    s, n, w, e = boxes["icefield"]
    lo, hi = real.execute(
        """SELECT MIN(lat), MAX(lat) FROM (SELECT lat FROM peak_points WHERE peak_id = 'athabasca'
           UNION ALL SELECT p.lat FROM route_points p JOIN routes r USING (route_id) WHERE r.region_id = 'icefield')"""
    ).fetchone()
    assert (hi - lo) * 111.195 + 20 == pytest.approx((n - s) * 111.195, abs=0.01)


def test_cli_min(tmp_path, capsys, monkeypatch):
    from mountain_software.avcan import client

    db_path = tmp_path / "m.sqlite"
    assert cli.main(["--db", str(db_path), "routes", "load"]) == 0
    monkeypatch.setattr(client, "http_fetch", FakeAvcan())
    assert cli.main(["--db", str(db_path), "avcan", "min", "--since", "2025-12-01", "--until", "2025-12-31",
                     "--raw-dir", str(tmp_path / "raw")]) == 0
    out = capsys.readouterr().out
    assert "8 reports seen, 6 inside our regions" in out
    assert "burstall         3 stored" in out
