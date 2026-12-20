"""P6-02: the Explor8ion adapter. Offline, against hand-written pages (tests/fixtures/web/)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from mountain_software import cli, db
from mountain_software.web import explor8ion as e8
from mountain_software.web.registry import load_sources, require_allowed
from test_web import FakeSite, fetcher

FIX = Path(__file__).parent / "fixtures" / "web"
REGISTRY = Path(__file__).parents[1] / "data" / "sources" / "web_sources.toml"
NOW = datetime(2026, 12, 20, 18, tzinfo=UTC)
ROBOTS = (200, b"User-agent: *\nContent-Signal: search=yes,ai-train=no,use=reference\nAllow: /\n\n"
               b"User-agent: ClaudeBot\nDisallow: /\n\nUser-agent: *\nAllow: /\nDisallow: /search/\n")


def site():
    return FakeSite({
        e8.LIST_URL: (FIX / "explor8ion_trips.html").read_bytes(),
        f"{e8.BASE}/trips/test-temple-ski/": (FIX / "explor8ion_trip_temple.html").read_bytes(),
        f"{e8.BASE}/trips/test-quiet-hike/": (FIX / "explor8ion_trip_hike.html").read_bytes(),
        f"{e8.BASE}/trips/test-old-lefroy/": (FIX / "explor8ion_trip_old.html").read_bytes(),
    }, robots=ROBOTS)


@pytest.fixture
def peaks(conn):
    conn.execute("INSERT INTO regions (region_id, name) VALUES ('lake_louise', 'Lake Louise')")
    conn.executemany(
        "INSERT INTO peaks (peak_id, name, region_id, summit_lat, summit_lon) VALUES (?, ?, 'lake_louise', ?, ?)",
        [("temple", "Mount Temple", 51.3511, -116.2067), ("lefroy", "Mount Lefroy", 51.3644, -116.2675)])
    return conn


def test_registry_allows_explor8ion_for_reference_only():
    src = require_allowed(load_sources(REGISTRY)["web_explor8ion"])
    assert src.adapter == "explor8ion" and src.delay_s == 10
    assert src.ai_extraction is False  # Content-Signal ai-train=no: never sent to a language model


def test_parse_list_dates_each_trip_from_its_year_section():
    entries = e8.parse_list((FIX / "explor8ion_trips.html").read_text(encoding="utf-8"))
    assert [(e.slug, e.title, e.observed_date, e.place) for e in entries] == [
        ("test-temple-ski", "Mount Temple", "2026-12-02", "Lake Louise, Banff National Park"),
        ("test-quiet-hike", "A Quiet Hill", "2026-06-14", "Front Ranges, Kananaskis Country"),
        ("test-old-lefroy", "An Old Climb", "2019-04-09", "Abbot Pass, Banff National Park")]


def test_parse_trip_reads_metadata_point_and_prose():
    t = e8.parse_trip((FIX / "explor8ion_trip_temple.html").read_text(encoding="utf-8"), f"{e8.BASE}/trips/test-temple-ski/")
    assert (t.slug, t.title, t.observed_date, t.place, t.activity) == (
        "test-temple-ski", "Mount Temple", "2026-12-02", "Lake Louise, Banff National Park", "ski")
    assert (t.lat, t.lon) == (51.348, -116.21)  # centre of the Gaia GPS map link
    assert "fresh wind slabs" in t.text and "Invented caption" in t.text
    assert "Copyright" not in t.text  # only the article prose
    with pytest.raises(ValueError):
        e8.parse_trip("<html>an album page</html>", f"{e8.BASE}/albums/fall/")


def test_crawl_reads_recent_trips_then_history_never_text(peaks, tmp_path):
    s = site()
    f, _ = fetcher(s)
    rep = e8.crawl(peaks, f, tmp_path, now=NOW)  # only trips from the last 60 days
    assert rep.errors == [] and rep.reports_new == 1
    assert "2 older trips not read yet" in rep.notes[0]
    row = peaks.execute("SELECT title, author, observed_date, published_date, kind, location_text FROM web_reports").fetchone()
    assert tuple(row) == ("Mount Temple", "Vern Dewit", "2026-12-02", None, "ski", "Lake Louise, Banff National Park")
    fact = peaks.execute("SELECT rule_id, label, peak_id, peak_how, length(quote) <= 200 FROM web_facts").fetchone()
    assert tuple(fact) == ("text.wind_slab", "loaded", "temple", "title", 1)
    cols = {r[1] for r in peaks.execute("PRAGMA table_info(web_reports)")}
    assert not cols & {"text", "body", "html"}
    assert all("/search/" not in u for u, _ in s.calls)

    rep2 = e8.crawl(peaks, f, tmp_path, now=NOW, history=5)
    assert rep2.reports_new == 2 and rep2.errors == []
    old = peaks.execute("SELECT f.peak_id, f.label FROM web_facts f JOIN web_reports r USING (url) "
                        "WHERE r.report_key = 'test-old-lefroy'").fetchone()
    assert tuple(old) == ("lefroy", "loaded")  # "Mount Lefroy" named in the quote
    before = len(s.calls)
    rep3 = e8.crawl(peaks, f, tmp_path, now=NOW, history=5)
    assert rep3.reports_new == 0 and len(s.calls) == before + 1  # only the list again
    assert peaks.execute("SELECT COUNT(*) FROM web_reports").fetchone()[0] == 3


def test_crawl_reports_a_changed_layout(peaks, tmp_path):
    f, _ = fetcher(FakeSite({e8.LIST_URL: b"<html>new design</html>"}, robots=ROBOTS))
    assert e8.crawl(peaks, f, tmp_path, now=NOW).errors == ["trip list: no trips found (page layout changed?)"]


def test_migration_17_adds_the_source_and_observed_date(conn):
    assert conn.execute("SELECT 1 FROM data_sources WHERE source_id = 'web_explor8ion'").fetchone()
    assert "observed_date" in {r[1] for r in conn.execute("PRAGMA table_info(web_reports)")}
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)


def test_cli_refuses_nothing_for_explor8ion_and_lists_it(tmp_path, capsys):
    assert cli.main(["--db", str(tmp_path / "d.sqlite"), "web", "sources"]) == 0
    out = capsys.readouterr().out
    line = next(ln for ln in out.splitlines() if ln.startswith("web_explor8ion"))
    assert "allowed" in line and "adapter explor8ion" in line


def test_feature_names_are_not_peaks(peaks):
    from mountain_software.web import facts as fx
    peaks.execute("INSERT INTO peaks (peak_id, name, region_id, summit_lat, summit_lon) "
                  "VALUES ('brazeau', 'Mount Brazeau', 'lake_louise', 52.55, -117.36)")
    refs = fx.peak_refs(peaks)
    far = (51.0, -115.0)  # no summit within 5 km
    assert fx.extract(refs, "Cornices everywhere.", "Replica Peak", "Le Grande Brazeau", *far)[0].peak_id is None
    assert fx.extract(refs, "Cornices everywhere.", "Ridge walk", "Brazeau Range", *far)[0].peak_id is None
    assert fx.extract(refs, "Cornices everywhere.", "Brazeau", "Jasper", *far)[0].peak_id == "brazeau"
    assert fx.extract(refs, "Cornices on Temple Glacier.", "", "", *far)[0].peak_id is None
    assert fx.extract(refs, "Cornices on Mount Temple.", "", "", *far)[0].peak_id == "temple"


def test_reparse_reads_cached_pages_without_requests(peaks, tmp_path):
    s = site()
    f, _ = fetcher(s)
    e8.crawl(peaks, f, tmp_path, now=NOW, history=5)
    peaks.execute("DELETE FROM web_facts")
    calls = len(s.calls)
    rep = e8.reparse(peaks, tmp_path)
    assert rep.errors == [] and rep.reports_new == 3 and len(s.calls) == calls
    assert peaks.execute("SELECT COUNT(*) FROM web_facts").fetchone()[0] == 2
    row = peaks.execute("SELECT observed_date, fetched_utc FROM web_reports WHERE report_key = 'test-temple-ski'").fetchone()
    assert tuple(row) == ("2026-12-02", "2026-12-20T18:00:00Z")  # fetch time kept, not the reparse time
