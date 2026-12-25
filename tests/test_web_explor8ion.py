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


# --- empty, malformed and partial pages -------------------------------------------------------

TEMPLE_URL = f"{e8.BASE}/trips/test-temple-ski/"


def temple(*swaps):
    """The Temple fixture page with some text replaced; each swap must hit, or the test proves nothing."""
    page = (FIX / "explor8ion_trip_temple.html").read_text(encoding="utf-8")
    for old, new in swaps:
        assert old in page
        page = page.replace(old, new)
    return page


def listing(items, year="2026"):
    return f'<h2 id="y{year}">{year}</h2><ul>{items}</ul>'


def item(slug="a-trip", title="A Trip", where="Dec 2, Lake Louise"):
    return f'<li><a class="title" href="/trips/{slug}/">{title}</a><p class="where">{where}</p></li>'


@pytest.mark.parametrize("page", ["", "<html></html>", listing(""), '<h2 id="yABCD">x</h2>' + item(), item()])
def test_list_without_trips_or_year_sections_is_empty(page):
    assert e8.parse_list(page) == []


@pytest.mark.parametrize(("where", "day", "place"), [
    ("Dec 2, Lake Louise, Banff", "2026-12-02", "Lake Louise, Banff"),
    ("Dec 2 &amp; 3, Lake Louise", "2026-12-02", "Lake Louise"),  # the first day of a longer trip
    ("Feb 30, Lake Louise", None, "Lake Louise"),  # no such day: the place is still good
    ("Feb 29, Lake Louise", None, "Lake Louise"),  # 2026 is not a leap year
    ("Xyz 2, Lake Louise", None, "Xyz 2, Lake Louise"),
    ("Lake Louise", None, "Lake Louise"),
    ("", None, ""),
])
def test_list_dates_and_places_from_odd_lines(where, day, place):
    (e,) = e8.parse_list(listing(item(where=where)))
    assert (e.observed_date, e.place) == (day, place)


def test_list_keeps_the_first_of_a_repeated_trip_and_skips_a_broken_item():
    page = listing(item(title="First") + item(title="Again") + '<li><a class="title" href="/trips/cut-off/">Cut'
                   + '</li>') + listing(item("b-trip", "B &amp; C"), "2025")
    assert [(e.slug, e.title) for e in e8.parse_list(page)] == [("a-trip", "First"), ("b-trip", "B & C")]


@pytest.mark.parametrize("missing", ["<article data-pagefind-body>", "<h1>"])
def test_trip_without_article_or_title_is_refused(missing):
    with pytest.raises(ValueError, match="not a trip page"):
        e8.parse_trip(temple((missing, "<div>")), TEMPLE_URL)


@pytest.mark.parametrize("when", ["", "sometime in December", "December 32, 2026", "Decembre 2, 2026", "2026-12-02"])
def test_trip_with_an_unreadable_date_has_none(when):
    t = e8.parse_trip(temple(("when:December 2, 2026", f"when:{when}")), TEMPLE_URL)
    assert t.observed_date is None and t.title == "Mount Temple"


@pytest.mark.parametrize("loc", ["-116.2100/951.3480", "-416.2/51.3", "1.2.3/51.3", "-/51.3", "-116.21/"])
def test_trip_with_a_bad_map_point_keeps_everything_else(loc):
    t = e8.parse_trip(temple(("-116.2100/51.3480", loc)), TEMPLE_URL)
    assert (t.lat, t.lon) == (None, None)
    assert t.observed_date == "2026-12-02" and "fresh wind slabs" in t.text


def test_trip_without_prose_or_metadata_is_partial_not_lost():
    page = "<article data-pagefind-body><h1>Bare</h1></article>"
    t = e8.parse_trip(page, f"{e8.BASE}/trips/bare/")
    assert (t.slug, t.title, t.observed_date, t.place, t.activity, t.lat, t.text) == ("bare", "Bare", None, "", "", None, "")


def test_crawl_fills_a_partial_page_from_the_list(peaks, tmp_path):
    s = site()
    s.pages[TEMPLE_URL] = temple(("when:December 2, 2026", "when:"), ("place:Lake Louise, Banff National Park", "place:")).encode()
    rep = e8.crawl(peaks, fetcher(s)[0], tmp_path, now=NOW)
    assert rep.errors == [] and rep.reports_new == 1
    row = peaks.execute("SELECT observed_date, location_text FROM web_reports").fetchone()
    assert tuple(row) == ("2026-12-02", "Lake Louise, Banff National Park")


@pytest.mark.parametrize("body", [b"", b"<html></html>", b"\xff\xfe\x00broken"])
def test_one_bad_page_is_reported_and_the_rest_is_stored(peaks, tmp_path, body):
    s = site()
    s.pages[TEMPLE_URL] = body
    rep = e8.crawl(peaks, fetcher(s)[0], tmp_path, now=NOW, history=5)
    assert rep.reports_new == 2
    assert len(rep.errors) == 1 and TEMPLE_URL in rep.errors[0]
    keys = {r[0] for r in peaks.execute("SELECT report_key FROM web_reports")}
    assert keys == {"test-quiet-hike", "test-old-lefroy"}
    s.pages[TEMPLE_URL] = temple().encode()  # the site is repaired: the next crawl picks the trip up
    assert e8.crawl(peaks, fetcher(s)[0], tmp_path, now=NOW).reports_new == 1


def test_an_empty_list_page_is_an_error_not_a_quiet_week(peaks, tmp_path):
    f, _ = fetcher(FakeSite({e8.LIST_URL: b""}, robots=ROBOTS))
    assert e8.crawl(peaks, f, tmp_path, now=NOW).errors == ["trip list: no trips found (page layout changed?)"]


def test_reparse_reports_a_damaged_raw_page_and_keeps_the_stored_row(peaks, tmp_path):
    e8.crawl(peaks, fetcher(site())[0], tmp_path, now=NOW, history=5)
    (tmp_path / "web_explor8ion" / "test-temple-ski.html").write_bytes(b"")
    (tmp_path / "web_explor8ion" / "test-old-lefroy.html").unlink()
    rep = e8.reparse(peaks, tmp_path)
    assert rep.reports_new == 1 and len(rep.errors) == 1 and "1 without a raw page" in rep.notes[0]
    assert peaks.execute("SELECT COUNT(*) FROM web_reports").fetchone()[0] == 3
