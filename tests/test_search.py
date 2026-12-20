"""P6-04: full-text search over peaks, web reports, MIN reports and observations. Offline."""

import pytest

from mountain_software import cli, db
from mountain_software import search as sr


@pytest.fixture
def filled(conn):
    conn.execute("INSERT INTO regions (region_id, name) VALUES ('lake_louise', 'Lake Louise')")
    conn.executemany("INSERT INTO peaks (peak_id, name, region_id, is_11000er) VALUES (?, ?, 'lake_louise', ?)",
                     [("temple", "Mount Temple", 1), ("lefroy", "Mount Lefroy", 1), ("fairview", "Fairview Mountain", 0)])
    conn.execute("""INSERT INTO web_reports (url, source_id, report_key, title, kind, location_text, author,
                        published_date, observed_date, fetched_utc, parser_version)
                    VALUES ('https://e.test/t/1', 'web_explor8ion', '1', 'Mount Temple in winter', 'ski',
                            'Lake Louise, Banff National Park', 'Author A', NULL, '2026-12-02', '2026-12-20T00:00:00Z', 'v')""")
    conn.execute("""INSERT INTO web_facts (url, rule_id, rule_version, label, quote, peak_id, peak_how, method_version)
                    VALUES ('https://e.test/t/1', 'text.wind_slab', '1', 'loaded',
                            'Fresh wind slabs were loading the east gullies below the col.', 'temple', 'title', 'v')""")
    conn.execute("""INSERT INTO web_reports (url, source_id, report_key, title, kind, location_text, author,
                        published_date, fetched_utc, parser_version)
                    VALUES ('https://m.test/r/2', 'web_mcr', '2', 'Quiet day at Lefroy', 'Ski Conditions',
                            'Abbot Pass', 'Guide B', '2025-03-01', '2025-03-02T00:00:00Z', 'v')""")
    return conn


def test_index_builds_itself_and_rebuilds_only_on_change(filled):
    assert sr.ensure_index(filled) is True
    assert sr.ensure_index(filled) is False  # nothing changed
    assert sr.counts(filled) == {"peak": 3, "web_report": 2}
    filled.execute("UPDATE web_facts SET quote = 'Cornices on the ridge, much longer quote now.'")
    assert sr.ensure_index(filled) is True


def test_search_stems_ranks_titles_and_shows_the_quote(filled):
    hits = sr.search(filled, "wind load")  # "load" finds "loading" through the stemmer
    assert [h.ref for h in hits] == ["https://e.test/t/1"]
    h = hits[0]
    assert (h.kind, h.peak_id, h.day) == ("web_report", "temple", "2026-12-02")
    assert "[wind]" in h.snippet and "[loading]" in h.snippet
    temple = sr.search(filled, "temple")
    assert temple[0].kind == "peak"  # title match ranks above a body match
    assert {x.ref for x in temple} == {"temple", "https://e.test/t/1"}


def test_filters_and_prefix(filled):
    assert {h.ref for h in sr.search(filled, "lef*")} == {"lefroy", "https://m.test/r/2"}
    assert [h.ref for h in sr.search(filled, "lefroy", kind="peak")] == ["lefroy"]
    assert sr.search(filled, "lefroy", since="2026-01-01", kind="web_report") == []
    assert [h.ref for h in sr.search(filled, "wind", peak_id="temple")] == ["https://e.test/t/1"]


def test_query_text_is_never_an_fts_operator(filled):
    assert sr.to_match('wind AND "slab" OR -x NEAR(') == '"wind" "AND" "slab" "OR" "-x" "NEAR"'
    assert sr.search(filled, 'NEAR( " OR') == []  # no syntax error, just no match
    assert sr.search(filled, "   ") == []


def test_migration_18_adds_the_index(conn):
    assert {"search_index", "search_meta"} <= db.table_names(conn)


def test_cli_search(tmp_path, capsys):
    path = tmp_path / "d.sqlite"
    c = db.connect(path)
    c.execute("INSERT INTO regions (region_id, name) VALUES ('r', 'Columbia Icefield')")
    c.execute("INSERT INTO peaks (peak_id, name, region_id) VALUES ('athabasca', 'Mount Athabasca', 'r')")
    c.commit()
    c.close()
    assert cli.main(["--db", str(path), "search", "athabasca"]) == 0
    out = capsys.readouterr().out
    assert "Mount Athabasca" in out and "1 results" in out and "1 peak" in out
