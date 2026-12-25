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


def _button_file(inbox, name="post-1.json", **over):
    import json

    inbox.mkdir(exist_ok=True)
    d = {"format": "mountain-capture-1", "saved_utc": "2026-12-24T10:00:00.000Z", "text": POST,
         "url": "https://www.facebook.com/groups/1/posts/22/?__cft__[0]=AZXsecret&__tn__=R#x"} | over
    (inbox / name).write_text(json.dumps(d), encoding="utf-8")


def test_button_files_are_stored_once_and_moved_away(peaks, tmp_path):
    inbox, raw = tmp_path / "in", tmp_path / "raw"
    _button_file(inbox)
    rep = cp.import_inbox(peaks, inbox, raw)
    assert (rep.new, rep.known, rep.errors) == (1, 0, []) and rep.facts == 2
    row = peaks.execute("SELECT * FROM captures").fetchone()
    assert (row["platform"], row["url"], row["captured_utc"]) == (
        "facebook", "https://www.facebook.com/groups/1/posts/22/", "2026-12-24T10:00:00Z")
    peaks.execute("UPDATE captures SET observed_date = '2026-12-20'")
    peaks.commit()
    _button_file(inbox)  # the same post again: what was added by hand stays
    assert cp.import_inbox(peaks, inbox, raw).known == 1
    assert peaks.execute("SELECT COUNT(*), MAX(observed_date) FROM captures").fetchone()[:] == (1, "2026-12-20")
    assert not list(inbox.iterdir()) and len(list((raw / "imported").iterdir())) == 2


def test_bad_button_files_are_set_aside_with_a_reason(peaks, tmp_path):
    inbox, raw = tmp_path / "in", tmp_path / "raw"
    _button_file(inbox, "post-a.json", format="other")
    _button_file(inbox, "post-b.json", text=" ")
    _button_file(inbox, "post-c.json", url="javascript:alert(1)")
    _button_file(inbox, "post-d.json", url="https://explor8ion.com/trips/x/")
    (inbox / "post-e.json").write_text("{", encoding="utf-8")
    (inbox / "holiday.json").write_text("{}", encoding="utf-8")  # not ours: never touched
    rep = cp.import_inbox(peaks, inbox, raw)
    assert rep.new == 0 and len(rep.errors) == 5 and "language model" in rep.errors[3]
    assert [p.name for p in inbox.iterdir()] == ["holiday.json"]
    assert peaks.execute("SELECT COUNT(*) FROM captures").fetchone()[0] == 0
    assert cp.import_inbox(peaks, tmp_path / "no-such-folder", raw).new == 0


@pytest.mark.parametrize("url, want", [
    ("https://m.facebook.com/story.php?story_fbid=5&id=6&mibextid=q", "https://m.facebook.com/story.php?story_fbid=5&id=6"),
    ("https://www.instagram.com/p/Ab1/?igsh=zz&img_index=1", "https://www.instagram.com/p/Ab1/"),
    ("https://forum.test/t?id=4&utm_source=x&fbclid=y", "https://forum.test/t?id=4"),
])
def test_links_lose_their_tracking_codes(url, want):
    assert cp.clean_url(url) == want


def test_the_button_can_only_act_on_a_click():
    """No standing access to any website, no page scripts, no network: what D94 promises."""
    import json
    import re
    from pathlib import Path

    folder = Path(__file__).resolve().parents[1] / "extension/capture-button"
    m = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert set(m["permissions"]) == {"activeTab", "scripting", "downloads", "contextMenus"}
    assert not {"host_permissions", "optional_host_permissions", "content_scripts", "externally_connectable"} & set(m)
    js = (folder / "worker.js").read_text(encoding="utf-8")
    assert not re.search(r"fetch\(|XMLHttpRequest|WebSocket|sendBeacon|scrollTo|scrollBy|\.click\(|cookies|alarms|tabs\.(create|update)", js)
    assert f'"{cp.INBOX.name}"' in js and cp.INBOX_FORMAT in js and str(cp.MAX_CHARS) in js

