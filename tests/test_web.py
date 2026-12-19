"""P6-01: source registry, polite fetcher, storm cadence, MCR adapter and facts. All offline."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from mountain_software import cli
from mountain_software.web import cadence as cad
from mountain_software.web import facts as fx
from mountain_software.web import mcr
from mountain_software.web.polite import USER_AGENT, Disallowed, PoliteFetcher
from mountain_software.web.registry import MIN_DELAY_S, NotAllowed, load_sources, require_allowed

FIX = Path(__file__).parent / "fixtures" / "web"
REGISTRY = Path(__file__).parents[1] / "data" / "sources" / "web_sources.toml"
NOW = datetime(2026, 12, 19, 18, tzinfo=UTC)


class Clock:
    """Fake monotonic clock; sleep moves it forward and records each wait."""

    def __init__(self):
        self.t = 1000.0
        self.waits = []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.waits.append(round(s, 3))
        self.t += s


class FakeSite:
    def __init__(self, pages, robots=(200, b"User-agent: *\nCrawl-delay: 10\nDisallow: /search/\n")):
        self.pages = pages
        self.robots = robots
        self.calls = []

    def __call__(self, url, headers):
        self.calls.append((url, headers["User-Agent"]))
        if url.endswith("/robots.txt"):
            if isinstance(self.robots, Exception):
                raise self.robots
            return self.robots
        if url in self.pages:
            return 200, self.pages[url]
        return 404, b"not found"


def fetcher(site, delay=10.0):
    clock = Clock()
    return PoliteFetcher(delay_s=delay, transport=site, clock=clock, sleep=clock.sleep), clock


# --- registry ---------------------------------------------------------------------------------

def test_registry_lists_mcr_as_the_only_crawlable_source():
    src = load_sources(REGISTRY)
    assert require_allowed(src["web_mcr"]).adapter == "mcr"
    assert src["web_mcr"].delay_s == 10
    for blocked in ("web_mountain_forecast", "web_meteoblue", "web_summitpost", "web_bobspirko"):
        with pytest.raises(NotAllowed):
            require_allowed(src[blocked])
    with pytest.raises(NotAllowed, match="no adapter"):
        require_allowed(src["web_explor8ion"])
    assert src["web_explor8ion"].ai_extraction is False  # its robots.txt says ai-train=no
    assert all(s.terms_checked for s in src.values())


def test_registry_never_goes_under_five_seconds(tmp_path):
    p = tmp_path / "r.toml"
    p.write_text('[[sources]]\nsource_id = "web_x"\nname = "x"\nbase_url = "https://x.test/"\nadapter = "mcr"\n'
                 'allowed = true\nterms_checked = "2026-12-19"\ncrawl_delay_s = 1\n', encoding="utf-8")
    assert load_sources(p)["web_x"].delay_s == MIN_DELAY_S
    p.write_text(p.read_text(encoding="utf-8").replace('terms_checked = "2026-12-19"', 'terms_checked = ""'), encoding="utf-8")
    with pytest.raises(NotAllowed, match="terms_checked"):
        require_allowed(load_sources(p)["web_x"])


# --- polite fetcher ---------------------------------------------------------------------------

def test_fetcher_reads_robots_once_waits_between_requests_and_names_itself():
    site = FakeSite({"https://x.test/a": b"A", "https://x.test/b": b"B"})
    f, clock = fetcher(site, delay=5)
    assert f.get("https://x.test/a") == (200, b"A")
    assert f.get("https://x.test/b") == (200, b"B")
    assert [u for u, _ in site.calls] == ["https://x.test/robots.txt", "https://x.test/a", "https://x.test/b"]
    assert all(ua == USER_AGENT for _, ua in site.calls)
    assert clock.waits == [10.0, 10.0]  # robots.txt Crawl-delay 10 beats our 5
    assert f.requests == 3


def test_fetcher_refuses_disallowed_paths_without_requesting():
    site = FakeSite({})
    f, _ = fetcher(site)
    with pytest.raises(Disallowed, match="disallows"):
        f.get("https://x.test/search/wind")
    assert [u for u, _ in site.calls] == ["https://x.test/robots.txt"]


def test_missing_robots_allows_but_unreadable_robots_refuses_the_host():
    f, _ = fetcher(FakeSite({"https://x.test/a": b"A"}, robots=(404, b"")))
    assert f.get("https://x.test/a")[0] == 200
    for robots in ((503, b""), OSError("network down")):
        site = FakeSite({"https://x.test/a": b"A"}, robots=robots)
        f, _ = fetcher(site)
        with pytest.raises(Disallowed, match="could not be read"):
            f.get("https://x.test/a")
        assert len(site.calls) == 1


# --- parsing and facts ------------------------------------------------------------------------

def test_parse_list_and_report():
    entries = mcr.parse_list((FIX / "mcr_list.html").read_text(encoding="utf-8"))
    assert [(e.nid, e.title) for e in entries] == [("9002", "Wind on the Temple ridge"), ("9001", "A quiet day")]
    r = mcr.parse_report((FIX / "mcr_report_9002.html").read_text(encoding="utf-8"), "https://mountainconditions.ca/node/9002")
    assert r.url == "https://mountainconditions.ca/reports/test-wind-on-temple"  # canonical link wins
    assert (r.nid, r.kind, r.location, r.author, r.published_date) == ("9002", "Ski Conditions", "Lake Louise", "Guide A", "2026-12-15")
    assert (r.lat, r.lon) == (51.3511, -116.2067)
    assert "wind slabs on the NE side" in r.text
    with pytest.raises(ValueError):
        mcr.parse_report("<html>a guide profile</html>", "https://mountainconditions.ca/node/5")


def test_name_variants():
    assert fx.name_variants("Mount Temple") == ["Mount Temple", "Mt. Temple", "Mt Temple", "Temple"]
    assert fx.name_variants("Mount Victoria (North)")[:2] == ["Mount Victoria (North)", "Mount Victoria"]
    assert "Hungabee" in fx.name_variants("Hungabee Mountain")
    assert "Twin" not in fx.name_variants("Mount Twin")  # too generic alone


@pytest.fixture
def peaks(conn):
    conn.execute("INSERT INTO regions (region_id, name) VALUES ('lake_louise', 'Lake Louise')")
    conn.executemany(
        "INSERT INTO peaks (peak_id, name, region_id, summit_lat, summit_lon) VALUES (?, ?, 'lake_louise', ?, ?)",
        [("temple", "Mount Temple", 51.3511, -116.2067), ("victoria_south", "Mount Victoria (South)", 51.3747, -116.2967),
         ("lefroy", "Mount Lefroy", 51.3644, -116.2675)])
    return conn


def test_facts_find_labels_quotes_and_peaks(peaks):
    refs = fx.peak_refs(peaks)
    text = ("Strong SW winds all day. Fresh wind slabs on the NE side of Mount Temple below the ridge. "
            "The south aspects were wind scoured down to old crust.")
    found = {f.rule_id: f for f in fx.extract(refs, text, "Lake Louise day", "", 51.36, -116.25)}
    assert found["text.wind_slab"].label == "loaded"
    assert (found["text.wind_slab"].peak_id, found["text.wind_slab"].peak_how) == ("temple", "quote")
    assert found["text.scoured"].label == "scoured"
    assert all(len(f.quote) <= 200 for f in found.values())
    # nothing named: the nearest summit within 5 km, else no peak
    near = fx.extract(refs, "Cornices are big.", "", "", 51.3650, -116.2680)
    assert (near[0].peak_id, near[0].peak_how) == ("lefroy", "nearest") and near[0].peak_distance_m < 200
    assert fx.extract(refs, "Cornices are big.", "", "", 52.5, -118.0)[0].peak_id is None
    # named in the title only
    t = fx.extract(refs, "Cornices are big.", "Old report on Victoria", "Abbot Pass")
    assert (t[0].peak_id, t[0].peak_how) == ("victoria_south", "title")
    # negated mentions are not facts
    assert fx.extract(refs, "We did not see any cornices failing.") == []


# --- crawl ------------------------------------------------------------------------------------

def mcr_site():
    pages = {mcr.LIST_URL: (FIX / "mcr_list.html").read_bytes()}
    for nid in ("9002", "9001", "8999"):
        body = (FIX / f"mcr_report_{nid}.html").read_bytes()
        pages[f"https://mountainconditions.ca/node/{nid}"] = body
    pages["https://mountainconditions.ca/reports/test-wind-on-temple"] = pages["https://mountainconditions.ca/node/9002"]
    pages["https://mountainconditions.ca/reports/test-quiet-day"] = pages["https://mountainconditions.ca/node/9001"]
    return FakeSite(pages)


def test_crawl_stores_links_metadata_and_facts_never_text(peaks, tmp_path):
    site = mcr_site()
    f, _ = fetcher(site)
    rep = mcr.crawl(peaks, f, tmp_path, now=NOW)
    assert rep.errors == [] and rep.reports_new == 2
    rows = peaks.execute("SELECT url, title, author, published_date, lat FROM web_reports ORDER BY url").fetchall()
    assert [tuple(r) for r in rows] == [
        ("https://mountainconditions.ca/reports/test-quiet-day", "A quiet day", "Guide B", "2026-12-11", 51.10),
        ("https://mountainconditions.ca/reports/test-wind-on-temple", "Wind on the Temple ridge", "Guide A", "2026-12-15", 51.3511)]
    labels = {r[0]: r[1] for r in peaks.execute("SELECT rule_id, label FROM web_facts")}
    assert labels == {"text.wind_slab": "loaded", "text.scoured": "scoured"}  # "did not see any cornices" is negated
    cols = {r[1] for r in peaks.execute("PRAGMA table_info(web_reports)")}
    assert not cols & {"text", "body", "html"}  # the report text is never stored
    fetches = peaks.execute("SELECT COUNT(*), SUM(http_status = 200) FROM web_fetches").fetchone()
    assert tuple(fetches) == (3, 3)
    assert (tmp_path / "web_mcr" / "9002.html").exists()  # raw page cached under the git-ignored raw dir

    # rerun: nothing new, no duplicates, only the list is fetched again
    before = len(site.calls)
    rep2 = mcr.crawl(peaks, f, tmp_path, now=NOW + timedelta(hours=6))
    assert rep2.reports_new == 0 and len(site.calls) == before + 1
    assert peaks.execute("SELECT COUNT(*) FROM web_reports").fetchone()[0] == 2


def test_history_walks_older_ids_and_skips_missing_ones(peaks, tmp_path):
    f, _ = fetcher(mcr_site())
    rep = mcr.crawl(peaks, f, tmp_path, now=NOW, history=3)  # ids 9000 (404), 8999, 8998 (404)
    assert rep.errors == [] and rep.reports_new == 3
    old = peaks.execute("SELECT f.peak_id, f.peak_how FROM web_facts f JOIN web_reports r USING (url) "
                        "WHERE r.report_key = '8999'").fetchone()
    assert tuple(old) == ("victoria_south", "title")


def test_crawl_reports_a_changed_layout(peaks, tmp_path):
    f, _ = fetcher(FakeSite({mcr.LIST_URL: b"<html>new design</html>"}))
    rep = mcr.crawl(peaks, f, tmp_path, now=NOW)
    assert rep.errors == ["report list: no reports found (page layout changed?)"]


# --- cadence ----------------------------------------------------------------------------------

def add_forecast(conn, snow_per_hour, wind700):
    conn.execute("INSERT INTO regions (region_id, name) VALUES ('r', 'r')")
    conn.execute("INSERT INTO weather_cells (cell_id, model, grid_lat, grid_lon, first_seen_utc) VALUES (1, 'gem_hrdps_continental', 51.4, -116.2, '2026-12-19T00:00:00Z')")
    conn.execute("""INSERT INTO weather_fetches (fetch_id, endpoint, product, model, params_json, raw_path, raw_sha256,
                        fetched_at_utc, issue_time_note, n_locations) VALUES (1, 'e', 'single_run', 'gem_hrdps_continental', '{}', 'raw',
                        'x', '2026-12-19T13:00:00Z', 'test', 1)""")
    for h in range(1, 30):
        t = (NOW + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")
        conn.execute(
            """INSERT INTO forecast_snapshots (cell_id, model, product, issue_time_utc, issue_time_known, valid_time_utc,
                   lead_hours, snowfall_cm, wind_speed_700hpa_kmh, method_version, fetch_id)
               VALUES (1, 'gem_hrdps_continental', 'single_run', '2026-12-19T12:00:00Z', 1, ?, ?, ?, ?, 'test', 1)""",
            (t, h + 6, snow_per_hour, wind700))


def test_cadence_is_daily_when_calm_and_six_hourly_in_a_storm(conn):
    assert cad.cadence(conn, NOW).interval_hours == 24  # no forecast stored
    add_forecast(conn, 0.1, 30)
    calm = cad.cadence(conn, NOW)
    assert (calm.interval_hours, calm.storm) == (24, False)
    conn.execute("UPDATE forecast_snapshots SET snowfall_cm = 0.5")  # 24 h x 0.5 = 12 cm
    storm = cad.cadence(conn, NOW)
    assert (storm.interval_hours, storm.storm) == (6, True) and "12 cm" in storm.reason
    conn.execute("UPDATE forecast_snapshots SET snowfall_cm = 0, wind_speed_700hpa_kmh = 75")
    assert cad.cadence(conn, NOW).storm


def test_due_follows_the_last_run(conn):
    assert cad.due(conn, "web_mcr", NOW)[0]
    conn.execute("INSERT INTO source_runs (source_id, started_utc, finished_utc, status) VALUES "
                 "('web_mcr', '2026-12-19T08:00:00Z', '2026-12-19T08:01:00Z', 'ok')")
    assert not cad.due(conn, "web_mcr", NOW)[0]  # 10 h ago, calm: daily
    assert cad.due(conn, "web_mcr", NOW + timedelta(hours=15))[0]


# --- CLI --------------------------------------------------------------------------------------

def test_cli_sources_and_refusals(tmp_path, capsys):
    assert cli.main(["--db", str(tmp_path / "d.sqlite"), "web", "sources"]) == 0
    out = capsys.readouterr().out
    assert "web_mcr" in out and "web_meteoblue" in out and "not crawled" in out
    assert cli.main(["--db", str(tmp_path / "d.sqlite"), "web", "crawl", "--source", "web_meteoblue"]) == 2
    assert "not crawled" in capsys.readouterr().out
