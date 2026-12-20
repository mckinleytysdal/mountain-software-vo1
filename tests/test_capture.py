"""P6-05: posts captured by hand. Offline."""

from datetime import UTC, datetime

import pytest

from mountain_software import capture as cp
from mountain_software import cli, db
from mountain_software import search as sr

NOW = datetime(2026, 12, 20, 18, tzinfo=UTC)
POST = ("Invented test post. Skied the Temple col yesterday. Big cornices building on the NE ridge of Mount Temple. "
        "The west slopes were wind scoured down to the old crust.")


@pytest.fixture
def peaks(conn):
    conn.execute("INSERT INTO regions (region_id, name) VALUES ('lake_louise', 'Lake Louise')")
    conn.executemany("INSERT INTO peaks (peak_id, name, region_id, summit_lat, summit_lon) VALUES (?, ?, 'lake_louise', ?, ?)",
                     [("temple", "Mount Temple", 51.3511, -116.2067), ("lefroy", "Mount Lefroy", 51.3644, -116.2675)])
    return conn


def test_capture_keeps_text_out_of_the_database(peaks, tmp_path):
    s = cp.add(peaks, POST, url="https://example.test/post/1", platform="facebook", author="A. Skier",
               posted="2026-12-19", observed="2026-12-18", raw_dir=tmp_path, now=NOW)
    assert s.new and s.raw_path.read_text(encoding="utf-8") == POST  # the text stays in the raw folder
    row = peaks.execute("SELECT * FROM captures").fetchone()
    assert (row["platform"], row["author"], row["posted_date"], row["observed_date"]) == (
        "facebook", "A. Skier", "2026-12-19", "2026-12-18")
    assert not {"text", "body"} & set(row.keys())
    facts = {f["rule_id"]: f for f in peaks.execute("SELECT * FROM capture_facts")}
    assert facts["text.deposit_features"]["label"] == "loaded"
    assert (facts["text.deposit_features"]["peak_id"], facts["text.deposit_features"]["peak_how"]) == ("temple", "quote")
    assert facts["text.scoured"]["label"] == "scoured"
    assert all(len(f["quote"]) <= 200 for f in facts.values())


def test_same_text_twice_is_one_capture_and_a_picked_peak_wins_unless_named(peaks, tmp_path):
    cp.add(peaks, POST, raw_dir=tmp_path, now=NOW)
    again = cp.add(peaks, POST, platform="forum", peak_id="lefroy", raw_dir=tmp_path, now=NOW)
    assert not again.new
    assert peaks.execute("SELECT COUNT(*), MAX(platform) FROM captures").fetchone()[:] == (1, "forum")
    hows = {r[0]: (r[1], r[2]) for r in peaks.execute("SELECT rule_id, peak_id, peak_how FROM capture_facts")}
    assert hows["text.deposit_features"] == ("temple", "quote")  # named in the quote
    assert hows["text.scoured"] == ("lefroy", "given")  # nothing named: the peak McKinley picked


@pytest.mark.parametrize("kwargs, msg", [
    ({"text": "  "}, "no text"),
    ({"text": "x", "platform": "myspace"}, "platform"),
    ({"text": "x", "url": "javascript:alert(1)"}, "http"),
    ({"text": "x", "posted": "19/12/2026"}, "YYYY-MM-DD"),
    ({"text": "x", "peak_id": "nowhere"}, "unknown peak"),
    ({"text": "x" * (cp.MAX_CHARS + 1)}, "one post"),
])
def test_refusals(peaks, tmp_path, kwargs, msg):
    text = kwargs.pop("text")
    with pytest.raises(cp.CaptureError, match=msg):
        cp.add(peaks, text, raw_dir=tmp_path, **kwargs)
    assert peaks.execute("SELECT COUNT(*) FROM captures").fetchone()[0] == 0


def test_captures_are_searchable_by_quote_not_by_text(peaks, tmp_path):
    cp.add(peaks, POST, author="A. Skier", raw_dir=tmp_path, now=NOW)
    assert [h.kind for h in sr.search(peaks, "cornices")] == ["capture"]
    assert sr.search(peaks, "yesterday") == []  # only in the pasted text, which is not indexed


def test_reextract_and_migration_19(peaks, tmp_path):
    cp.add(peaks, POST, raw_dir=tmp_path, now=NOW)
    peaks.execute("DELETE FROM capture_facts")
    assert cp.reextract(peaks) == (1, 2)
    assert {"captures", "capture_facts"} <= db.table_names(peaks)


def test_cli_capture(tmp_path, capsys):
    path = tmp_path / "d.sqlite"
    c = db.connect(path)
    c.execute("INSERT INTO regions (region_id, name) VALUES ('r', 'r')")
    c.execute("INSERT INTO peaks (peak_id, name, region_id) VALUES ('temple', 'Mount Temple', 'r')")
    c.commit()
    c.close()
    post = tmp_path / "post.txt"
    post.write_text(POST, encoding="utf-8")
    base = ["--db", str(path), "capture"]
    assert cli.main(base + ["add", "--file", str(post), "--platform", "forum", "--raw-dir", str(tmp_path / "raw")]) == 0
    out = capsys.readouterr().out
    assert "capture 1 saved" in out and "loaded" in out
    assert cli.main(base + ["add", "--text", "x", "--file", str(post)]) == 2
    capsys.readouterr()
    assert cli.main(base + ["list"]) == 0
    assert "1 captures shown" in capsys.readouterr().out
