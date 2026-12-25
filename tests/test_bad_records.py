"""One malformed record, or one short outage, must not lose the rest of a run. Every collector, offline."""

import copy
import http.client
import json
import urllib.error
from datetime import UTC, date, datetime

import pytest

from fake_avcan import FakeAvcan, FakeStations, load
from mountain_software import net
from mountain_software.avcan import client
from mountain_software.avcan import forecasts as fc
from mountain_software.avcan import min as mn
from mountain_software.labels import candidates as lc
from mountain_software.validation import stations as st
from mountain_software.weather import multimodel as mm
from mountain_software.weather import openmeteo as om
from test_multimodel import FakeApi, fake_response
from test_multimodel import peaks as peaks  # noqa: PLC0414 - a fixture

NOW = datetime(2026, 12, 18, 1, tzinfo=UTC)
NO_SLEEP = lambda s: None  # noqa: E731


def http_error(code):
    return urllib.error.HTTPError("https://x.test", code, "x", {}, None)


# --- the shared retry -------------------------------------------------------------------------

def failing(*failures):
    left = list(failures)

    def call():
        if left:
            raise left.pop(0)
        return "answer"
    return call


@pytest.mark.parametrize("failure", [http_error(503), http_error(429), TimeoutError(), ConnectionResetError(),
                                     http.client.IncompleteRead(b""), urllib.error.URLError("no route")])
def test_short_trouble_is_retried_with_growing_waits(failure):
    waits = []
    assert net.with_retry(failing(failure, failure), "x", wait_s=5, sleep=waits.append) == "answer"
    assert waits == [5, 10]


@pytest.mark.parametrize("failure", [http_error(404), http_error(400), ValueError("bad"), KeyError("k")])
def test_a_real_error_is_not_retried(failure):
    with pytest.raises(type(failure)):
        net.with_retry(failing(failure), "x", sleep=lambda s: pytest.fail("waited"))


def test_the_last_failure_is_raised():
    with pytest.raises(TimeoutError):
        net.with_retry(failing(*[TimeoutError()] * 3), "x", tries=3, sleep=NO_SLEEP)


@pytest.mark.parametrize("failure", [ConnectionResetError("reset"), http.client.IncompleteRead(b""), http_error(500)])
def test_avalanche_canada_trouble_has_one_error_type(monkeypatch, failure):
    monkeypatch.setattr(net.time, "sleep", NO_SLEEP)
    monkeypatch.setattr(client.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(failure))
    with pytest.raises(client.AvcanError, match="https://x.test"):
        client.http_fetch("https://x.test")


# --- MIN reports ------------------------------------------------------------------------------

@pytest.fixture
def everywhere(conn):
    """One summit-grid point on every fixture report, so all 8 lie inside the region."""
    conn.execute("INSERT INTO regions (region_id, name) VALUES ('r', 'R')")
    conn.execute("INSERT INTO peaks (peak_id, name, region_id) VALUES ('p', 'P', 'r')")
    for n, item in enumerate(load("min_list.json")["items"]):
        conn.execute("INSERT INTO peak_points (peak_id, point_id, ring, ring_m, lat, lon, method_version) VALUES ('p', ?, 0, 0, ?, ?, 't')",
                     (n, item["location"]["latitude"], item["location"]["longitude"]))
    conn.commit()
    return conn


def collect_min(conn, tmp_path, change=lambda items: None, **kw):
    api, page = FakeAvcan(), load("min_list.json")
    change(page["items"])
    api.min_list = lambda url: page
    return mn.collect(conn, api, date(2026, 12, 10), date(2026, 12, 12), tmp_path, now=NOW, **kw)


@pytest.mark.parametrize("change", [
    lambda i: i[0].pop("submissionID"),
    lambda i: i[0]["location"].update(latitude="n/a"),
    lambda i: i[0].update(datetime="not a time"),
    lambda i: i[0].update(datetime="2026-12-11T10:00:00"),  # no time zone: we would have to guess
    lambda i: (i[0].pop("datetime", None), i[0].pop("date", None)),
    lambda i: i[0].update(location="Bow Summit"),
    lambda i: i.__setitem__(0, None),
], ids=["no id", "latitude is text", "bad time", "time without zone", "no date", "location is text", "null item"])
def test_one_bad_min_report_does_not_lose_the_window(everywhere, tmp_path, change):
    rep = collect_min(everywhere, tmp_path, change)
    assert everywhere.execute("SELECT COUNT(*) FROM min_submissions").fetchone()[0] == 7
    assert len(rep.errors) == 1 and rep.rows_written == 7
    assert everywhere.execute("SELECT status FROM source_runs").fetchone()[0] == "partial"


def test_a_min_report_is_only_unchanged_once_it_is_stored(everywhere, tmp_path, monkeypatch):
    """A crash between the raw file and the database used to hide an edited report for ever."""
    collect_min(everywhere, tmp_path)
    edit = lambda i: i[0].update(username="new-name")  # noqa: E731
    with monkeypatch.context() as m:
        m.setattr(mn, "store_submissions", lambda *a: (_ for _ in ()).throw(RuntimeError("power cut")))
        with pytest.raises(RuntimeError):
            collect_min(everywhere, tmp_path, edit)
    assert collect_min(everywhere, tmp_path, edit).rows_written == 1
    assert everywhere.execute("SELECT COUNT(*) FROM min_submissions WHERE author = 'new-name'").fetchone()[0] == 1


@pytest.mark.parametrize("raw", ["", "{cut off", "[]", "null"])
def test_a_damaged_raw_report_counts_as_without_text(tmp_path, raw):
    path = tmp_path / "submission_x.json"
    path.write_text(raw, encoding="utf-8")
    assert lc.report_text(str(path)) is None


# --- official forecasts -----------------------------------------------------------------------

@pytest.mark.parametrize("change", [
    lambda p: p["report"].update(dateIssued=None), lambda p: p["report"].update(validUntil="soon"),
    lambda p: p.update(area=None), lambda p: p.update(report="text"),
])
def test_one_bad_forecast_is_reported_and_the_others_kept(change):
    products = load("products.json")
    good = len(fc.parse_products(products))
    broken = copy.deepcopy(products)
    change(broken[0])
    errors = []
    assert len(fc.parse_products([None, *broken], errors)) == good - 1
    assert len(errors) == 2


# --- stations ---------------------------------------------------------------------------------

@pytest.mark.parametrize("change", [
    {"measurementDateTime": "yesterday"}, {"measurementDateTime": None}, {"windSpeedAvg": "n/a"}, {"airTempAvg": [1]},
])
def test_one_bad_measurement_costs_one_hour(conn, tmp_path, change):
    api = FakeStations()

    def fetch(url, params=None):
        body = api(url, params)
        if "/111/" in url:
            body[5].update(change)
        return body

    rep = st.collect(conn, fetch, days=1, now=NOW, raw_dir=tmp_path, sleep=NO_SLEEP)
    assert conn.execute("SELECT COUNT(*) FROM station_obs WHERE station_id = 111").fetchone()[0] == 23
    assert rep.stations == 3 and len(rep.errors) == 1 and "1 of 24" in rep.errors[0]


def test_a_station_answer_of_another_shape_is_that_stations_error(conn, tmp_path):
    api = FakeStations()
    rep = st.collect(conn, lambda url, params=None: {"error": "x"} if "/111/" in url else api(url, params),
                     days=1, now=NOW, raw_dir=tmp_path, sleep=NO_SLEEP)
    assert rep.stations == 2 and len(rep.errors) == 1


# --- Open-Meteo -------------------------------------------------------------------------------

def test_a_busy_server_is_retried_and_a_missing_run_is_not():
    busy = (502, {"error": True, "reason": "non-JSON response: Bad Gateway"})
    answers = [busy, (503, None), (200, {"ok": 1})]
    assert om.call_with_retry(lambda u, p: answers.pop(0), "u", {}, sleep=NO_SLEEP) == (200, {"ok": 1})
    with pytest.raises(om.OpenMeteoError, match="Bad Gateway"):
        om.call_with_retry(lambda u, p: busy, "u", {}, sleep=NO_SLEEP)
    calls = []
    with pytest.raises(om.RunNotAvailable):
        om.call_with_retry(lambda u, p: calls.append(1) or (500, {"error": True, "reason": "run is not available"}), "u", {})
    assert len(calls) == 1


class OddApi(FakeApi):
    """Answers like Open-Meteo, with one location of the first batch changed."""

    def __init__(self, change):
        super().__init__()
        self.change = change

    def __call__(self, url, params):
        status, body = super().__call__(url, params)
        body = [copy.deepcopy(loc) for loc in body]  # separately: the fake shares one hourly block
        if len(self.calls) == 1:
            self.change(body[0])
        return status, body


FIRST = "temperature_850hPa_ecmwf_ifs025"


@pytest.mark.parametrize("change", [
    lambda loc: loc.pop("hourly"),
    lambda loc: loc["hourly"].pop("time"),
    lambda loc: loc["hourly"].update({FIRST: [1.0]}),
    lambda loc: loc["hourly"].update({FIRST: ["cold"] * 3}),
    lambda loc: loc["hourly"].update(time=["2026-12-19T00:00", "?", "2026-12-19T02:00"]),
    lambda loc: loc.update(utc_offset_seconds=-25200),
    lambda loc: loc.update(hourly_units={FIRST: "°F"}),
], ids=["no hourly", "no time", "short column", "text value", "bad time", "local time", "Fahrenheit"])
def test_one_bad_location_costs_one_peak(peaks, tmp_path, change):  # noqa: F811
    rep = mm.collect(peaks, OddApi(change), raw_dir=tmp_path, now=NOW)
    assert rep.peaks == 11 and len(rep.errors) == 1 and "p00" in rep.errors[0]
    assert {r[0] for r in peaks.execute("SELECT DISTINCT peak_id FROM mm_levels")} == {f"p{i:02d}" for i in range(1, 12)}
    assert [r[0] for r in peaks.execute("SELECT n_locations FROM mm_fetches ORDER BY 1")] == [2, 9]


def test_an_outage_keeps_the_batches_before_it(peaks, tmp_path):  # noqa: F811
    api = FakeApi()

    def fetch(url, params):
        if api.calls:
            raise OSError("network down")
        return api(url, params)

    rep = mm.collect(peaks, fetch, raw_dir=tmp_path, now=NOW, sleep=NO_SLEEP)
    assert rep.peaks == 10 and rep.rows_written > 0
    assert len(rep.errors) == 1 and "network down" in rep.errors[0]


def test_the_fake_answer_has_the_real_shape():
    json.dumps(fake_response(2))
