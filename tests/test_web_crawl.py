"""The crawl loop both web adapters share: what is logged, and what one bad page does to the rest. Offline."""

import http.client
from datetime import UTC, datetime
from pathlib import Path

import pytest

from mountain_software.web import explor8ion as e8
from mountain_software.web import mcr
from test_web import FakeSite, fetcher, mcr_site

FIX = Path(__file__).parent / "fixtures" / "web"
NOW = datetime(2026, 12, 19, 18, tzinfo=UTC)
WIND, QUIET = f"{mcr.BASE}/reports/test-wind-on-temple", f"{mcr.BASE}/reports/test-quiet-day"
TEMPLE = f"{e8.BASE}/trips/test-temple-ski/"


def fetch_log(conn):
    return [tuple(r) for r in conn.execute("SELECT url, http_status, note IS NOT NULL FROM web_fetches ORDER BY fetch_id")]


def trips_site(**kw):
    return FakeSite({e8.LIST_URL: (FIX / "explor8ion_trips.html").read_bytes(),
                     TEMPLE: (FIX / "explor8ion_trip_temple.html").read_bytes()}, **kw)


class Flaky(FakeSite):
    """Fails ``times`` times on one URL before it answers."""

    def __init__(self, pages, url, failure, times):
        super().__init__(pages)
        self.url, self.failure, self.left = url, failure, times

    def __call__(self, url, headers):
        if url == self.url and self.left:
            self.left -= 1
            self.calls.append((url, headers["User-Agent"]))
            if isinstance(self.failure, Exception):
                raise self.failure
            return self.failure, b"busy"
        return super().__call__(url, headers)


# --- the request log --------------------------------------------------------------------------

def test_a_refusal_by_robots_stays_in_the_log(conn, tmp_path):
    f, _ = fetcher(trips_site(robots=(200, b"User-agent: *\nDisallow: /trips/test\n")))
    rep = e8.crawl(conn, f, tmp_path, now=NOW)
    assert len(rep.errors) == 1 and "robots.txt disallows" in rep.errors[0]
    assert fetch_log(conn) == [(e8.LIST_URL, 200, 0), (TEMPLE, None, 1)]


def test_one_refusal_ends_the_crawl_of_that_site(conn, tmp_path):
    """robots.txt refuses both reports: asking for the second one after the first refusal would be rude."""
    f, _ = fetcher(FakeSite(mcr_site().pages, robots=(200, b"User-agent: *\nDisallow: /reports/test\n")))
    rep = mcr.crawl(conn, f, tmp_path, now=NOW)
    assert len(rep.errors) == 1 and "robots.txt disallows" in rep.errors[0]
    refused = [url for url, status, _ in fetch_log(conn) if status is None]
    assert len(refused) == 1 and refused[0] in (WIND, QUIET)


def test_a_refused_list_is_an_error_line_not_a_crash(conn, tmp_path):
    f, _ = fetcher(FakeSite({}, robots=(503, b"")))
    rep = mcr.crawl(conn, f, tmp_path, now=NOW)
    assert len(rep.errors) == 1 and "could not be read" in rep.errors[0]
    assert fetch_log(conn) == [(mcr.LIST_URL, None, 1)]


def test_a_page_that_cannot_be_read_stays_in_the_log(conn, tmp_path):
    site = trips_site()
    site.pages[TEMPLE] = b"<html></html>"
    rep = e8.crawl(conn, fetcher(site)[0], tmp_path, now=NOW)
    assert rep.reports_new == 0 and "not a trip page" in rep.errors[0]
    assert fetch_log(conn) == [(e8.LIST_URL, 200, 0), (TEMPLE, 200, 0)]
    assert (tmp_path / "web_explor8ion" / "test-temple-ski.html").exists()  # kept to see what changed


def test_a_network_failure_is_logged_and_the_next_page_is_read(conn, tmp_path):
    pages = mcr_site().pages
    rep = mcr.crawl(conn, fetcher(Flaky(pages, WIND, ConnectionResetError("reset"), times=9))[0], tmp_path, now=NOW)
    assert rep.reports_new == 1 and len(rep.errors) == 1 and "reset" in rep.errors[0]
    assert (WIND, None, 1) in fetch_log(conn)


# --- layout changes ---------------------------------------------------------------------------

def test_mcr_says_when_listed_reports_cannot_be_read(conn, tmp_path):
    """The list still works but the report pages changed: this used to look like a quiet week."""
    site = mcr_site()
    site.pages[WIND] = site.pages[QUIET] = b"<html>new layout</html>"
    rep = mcr.crawl(conn, fetcher(site)[0], tmp_path, now=NOW)
    assert rep.reports_new == 0
    assert len(rep.errors) == 2 and all("not a report page" in e for e in rep.errors)


def test_mcr_guessed_ids_that_are_not_reports_stay_quiet(conn, tmp_path):
    site = mcr_site()
    site.pages[f"{mcr.BASE}/node/9000"] = b"<html>a guide profile</html>"
    rep = mcr.crawl(conn, fetcher(site)[0], tmp_path, now=NOW, history=2)
    assert rep.errors == [] and rep.reports_new == 3


# --- one more try -----------------------------------------------------------------------------

@pytest.mark.parametrize("failure", [ConnectionResetError("reset"), TimeoutError("slow"), http.client.IncompleteRead(b""), 503])
def test_a_short_outage_is_tried_once_more_at_the_polite_pace(failure):
    f, clock = fetcher(Flaky({"https://x.test/a": b"A"}, "https://x.test/a", failure, times=1), delay=5)
    assert f.get("https://x.test/a") == (200, b"A")
    assert f.requests == 3  # robots.txt and two tries
    assert clock.waits == [10.0, 10.0]  # the second try waits its turn too


def test_an_outage_that_lasts_is_not_hammered():
    site = Flaky({}, "https://x.test/a", 503, times=9)
    assert fetcher(site)[0].get("https://x.test/a")[0] == 503
    assert len(site.calls) == 3
    site = Flaky({}, "https://x.test/a", ConnectionResetError("reset"), times=9)
    with pytest.raises(ConnectionResetError):
        fetcher(site)[0].get("https://x.test/a")
    assert len(site.calls) == 3


@pytest.mark.parametrize("status", [403, 404, 429])
def test_an_answer_is_an_answer(status):
    """Refused, missing or told to slow down: asking again at once would be rude."""
    site = Flaky({}, "https://x.test/a", status, times=9)
    assert fetcher(site)[0].get("https://x.test/a")[0] == status
    assert len(site.calls) == 2


# --- malformed fields -------------------------------------------------------------------------

@pytest.mark.parametrize(("text", "day"), [
    ("Dec 15, 2026", "2026-12-15"), ("Posted Jan 2, 2026 by", "2026-01-02"), ("Feb 29, 2024", "2024-02-29"),
    ("Feb 31, 2026", None), ("Feb 29, 2026", None), ("Dec 0, 2026", None), ("Foo 3, 2026", None), ("", None), (None, None),
])
def test_mcr_dates_are_real_days(text, day):
    assert mcr.parse_date(text) == day


@pytest.mark.parametrize(("lat", "lon"), [("951.3511", "-116.2067"), ("51.35", "-316.2"), ("51.3.5", "-116.2"), (".", "-116.2")])
def test_mcr_drops_a_point_that_is_not_on_the_globe(lat, lon):
    page = (FIX / "mcr_report_9002.html").read_text(encoding="utf-8")
    r = mcr.parse_report(page.replace('"lat":51.3511,"lon":-116.2067', f'"lat":{lat},"lon":{lon}'), "u")
    assert (r.lat, r.lon) == (None, None)
    assert r.title == "Wind on the Temple ridge"  # the rest of the report is kept


def test_mcr_report_with_missing_parts():
    page = '<article class="node node-reports" data-nid="7" ><h2 >Only a title</h2></article>'
    r = mcr.parse_report(page, "u")
    assert (r.nid, r.title, r.kind, r.location, r.author, r.published_date, r.lat, r.text) == ("7", "Only a title", "", "", "", None, None, "")


@pytest.mark.parametrize("page", ["", " ", "<html></html>", "\ufffd\ufffd", "data-nid="])
def test_empty_pages(page):
    assert mcr.parse_list(page) == [] and e8.parse_list(page) == []
    with pytest.raises(ValueError):
        mcr.parse_report(page, "u")
    with pytest.raises(ValueError):
        e8.parse_trip(page, TEMPLE)
