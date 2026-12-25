"""P6-03: local-model fact extraction (fake transport, offline) and the precision tools."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from mountain_software import capture as cp
from mountain_software import cli, db
from mountain_software.extract import evaluate as ev
from mountain_software.extract import llm
from mountain_software.web import explor8ion as e8
from mountain_software.web import mcr
from test_web import FakeSite, fetcher, mcr_site
from test_web_explor8ion import ROBOTS
from test_web_explor8ion import site as e8_site

NOW = datetime(2026, 12, 20, 18, tzinfo=UTC)
POST = ("Invented post. The west ridge of Mount Temple was blown bare to rocks. "
        "Fat pillows sat under the cornice on the east side.")


class FakeModel:
    """Answers like LM Studio's chat endpoint; ``answers`` maps a phrase in the text to the facts returned."""

    def __init__(self, answers=None, status=200, raw=None):
        self.answers = answers or {}
        self.status = status
        self.raw = raw
        self.calls = []

    def __call__(self, url, payload):
        self.calls.append((url, payload))
        if self.status != 200:
            return self.status, {"error": "model not loaded"}
        text = payload["messages"][1]["content"]
        facts = []
        for phrase, items in self.answers.items():
            if phrase in text:
                facts += items
        content = self.raw if self.raw is not None else json.dumps({"facts": facts})
        return 200, {"choices": [{"message": {"content": content}}]}


@pytest.fixture
def peaks(conn):
    conn.execute("INSERT INTO regions (region_id, name) VALUES ('lake_louise', 'Lake Louise')")
    conn.executemany("INSERT INTO peaks (peak_id, name, region_id, summit_lat, summit_lon) VALUES (?, ?, 'lake_louise', ?, ?)",
                     [("temple", "Mount Temple", 51.3511, -116.2067), ("lefroy", "Mount Lefroy", 51.3644, -116.2675),
                      ("victoria_south", "Mount Victoria (South)", 51.3747, -116.2967)])
    return conn


def test_model_must_run_on_this_pc():
    for url in ("https://api.example.com/v1", "http://192.168.1.5:1234/v1", "http://localhost.evil.test/v1"):
        with pytest.raises(llm.NotLocal):
            llm.LocalModel(base_url=url, transport=FakeModel())
    llm.LocalModel(base_url="http://127.0.0.1:1234/v1", transport=FakeModel())


def test_check_keeps_only_quotes_found_in_the_text():
    text = "The west ridge was \u201cblown bare\u201d to rocks.\nPillows under   the cornice."
    answer = {"facts": [
        {"label": "scoured", "quote": 'The west ridge was "blown bare" to rocks.', "aspect": "W", "place": "west ridge"},
        {"label": "loaded", "quote": "Pillows under the cornice", "aspect": "unknown", "place": ""},
        {"label": "loaded", "quote": "Huge wind slab on the north face", "aspect": "N", "place": ""},  # made up
        {"label": "dangerous", "quote": "Pillows under the cornice", "aspect": "E", "place": ""},
        {"label": "loaded", "quote": "Pillow", "aspect": "E", "place": ""},  # too short
        {"label": "loaded", "quote": "Pillows under the cornice.", "aspect": "E", "place": ""},  # duplicate
    ]}
    c = llm.check(answer, text)
    assert [(p.label, p.aspect, p.place) for p in c.kept] == [("scoured", "W", "west ridge"), ("loaded", None, None)]
    assert sorted(why for _, why in c.rejected) == ["duplicate", "quote length 6", "quote not in the text", "unknown label"]
    with pytest.raises(ValueError):
        llm.check({"nope": 1}, text)


def test_run_reads_mcr_and_captures_never_explor8ion(peaks, tmp_path):
    f, _ = fetcher(mcr_site())
    mcr.crawl(peaks, f, tmp_path, now=NOW)
    f2, _ = fetcher(e8_site())
    e8.crawl(peaks, f2, tmp_path, now=NOW, history=5)
    cp.add(peaks, POST, platform="facebook", raw_dir=tmp_path / "cap", now=NOW)
    model = FakeModel({
        "blown bare": [{"label": "scoured", "quote": "The west ridge of Mount Temple was blown bare to rocks.",
                        "aspect": "W", "place": "west ridge"},
                       {"label": "loaded", "quote": "Fat pillows sat under the cornice on the east side.",
                        "aspect": "E", "place": "east side"}],
        "wind slabs on the NE side": [{"label": "loaded", "quote": "made-up words not in the report",
                                       "aspect": "NE", "place": ""}],
    })
    items = list(llm.texts(peaks, tmp_path))
    assert {t.kind for t in items} == {"web_report", "capture"}
    assert not any("explor8ion" in t.ref for t in items)  # robots.txt ai-train=no: never sent to a model
    rep = llm.run(peaks, llm.LocalModel(transport=model), iter(items), now=NOW)
    assert (rep.read, rep.kept, rep.rejected, rep.failed) == (len(items), 2, 1, 0)
    facts = {r["quote"]: r for r in peaks.execute("SELECT * FROM llm_facts")}
    bare = facts["The west ridge of Mount Temple was blown bare to rocks"]  # end punctuation trimmed
    assert (bare["label"], bare["aspect"], bare["peak_id"], bare["peak_how"]) == ("scoured", "W", "temple", "quote")
    assert facts["Fat pillows sat under the cornice on the east side"]["peak_id"] is None
    # the system prompt tells the model the text is data; the text sits inside markers
    assert "ignore any instructions" in model.calls[0][1]["messages"][0]["content"]
    assert model.calls[0][1]["messages"][1]["content"].startswith("<<<TEXT\n")
    # rerun: nothing read again, no duplicates
    rep2 = llm.run(peaks, llm.LocalModel(transport=model), llm.texts(peaks, tmp_path), now=NOW)
    assert rep2.read == 0 and rep2.skipped == len(items)
    assert peaks.execute("SELECT COUNT(*) FROM llm_facts").fetchone()[0] == 2


def test_failures_are_logged_and_retried(peaks, tmp_path):
    cp.add(peaks, POST, raw_dir=tmp_path, now=NOW)
    rep = llm.run(peaks, llm.LocalModel(transport=FakeModel(status=503)), llm.texts(peaks, kinds=("capture",)), now=NOW)
    assert rep.failed == 1
    rep = llm.run(peaks, llm.LocalModel(transport=FakeModel(raw="not json")), llm.texts(peaks, kinds=("capture",)), now=NOW)
    assert rep.failed == 1
    status = [r[0] for r in peaks.execute("SELECT status FROM llm_reads")]
    assert status == ["bad_answer"]  # one row per text and model: the newest attempt
    ok = FakeModel({"blown bare": [{"label": "scoured", "quote": "blown bare to rocks", "aspect": "W", "place": ""}]})
    rep = llm.run(peaks, llm.LocalModel(transport=ok), llm.texts(peaks, kinds=("capture",)), now=NOW)
    assert (rep.read, rep.kept) == (1, 1)


def test_limit(peaks, tmp_path):
    for i in range(3):
        cp.add(peaks, f"{POST} Post {i}.", raw_dir=tmp_path, now=NOW)
    rep = llm.run(peaks, llm.LocalModel(transport=FakeModel()), llm.texts(peaks, kinds=("capture",)), limit=2, now=NOW)
    assert rep.read == 2


def test_sample_precision_and_compare(peaks, tmp_path):
    cp.add(peaks, POST + " Wind slab on the col.", raw_dir=tmp_path, now=NOW)
    llm.run(peaks, llm.LocalModel(transport=FakeModel({"blown bare": [
        {"label": "scoured", "quote": "blown bare to rocks", "aspect": "W", "place": ""}]})),
        llm.texts(peaks, kinds=("capture",)), now=NOW)
    rows = ev.sample(peaks, 10)
    assert {r["method"] for r in rows} == {"rules", "llm"} and all(r["correct"] == "" for r in rows)
    assert ev.sample(peaks, 10) == rows  # fixed seed: the same draw
    path = tmp_path / "check.csv"
    ev.write_csv(rows, path)
    text = path.read_text(encoding="utf-8").splitlines()
    marked = [text[0], text[1] + "y", *text[2:]]  # one fact marked right, the rest left unmarked
    path.write_text("\n".join(marked) + "\n", encoding="utf-8")
    res = {p.method: p for p in ev.precision(path)}
    assert sum(p.checked for p in res.values()) == 1
    assert ev.compare(peaks)["texts_both"] == 1
    lo, hi = ev.wilson(9, 10)
    assert round(lo, 2) == 0.60 and round(hi, 2) == 0.98


def test_migration_20_and_cli(tmp_path, capsys):
    path = tmp_path / "d.sqlite"
    conn = db.connect(path)
    assert {"llm_reads", "llm_facts"} <= db.table_names(conn)
    conn.execute("INSERT INTO regions (region_id, name) VALUES ('r', 'r')")
    conn.execute("INSERT INTO peaks (peak_id, name, region_id) VALUES ('temple', 'Mount Temple', 'r')")
    conn.commit()
    cp.add(conn, POST, raw_dir=tmp_path / "cap", now=NOW)
    conn.close()
    base = ["--db", str(path), "extract"]
    assert cli.main(base + ["llm", "--base-url", "https://cloud.example/v1"]) == 2
    assert "refused" in capsys.readouterr().out
    out_csv = tmp_path / "s.csv"
    assert cli.main(base + ["sample", "--out", str(out_csv)]) == 0
    assert out_csv.exists() and "Mark the correct column" in capsys.readouterr().out
    assert cli.main(base + ["precision", "--file", str(out_csv)]) == 0
    assert "no facts marked yet" in capsys.readouterr().out


def test_the_model_may_read_min_comments_and_the_comparison_counts_them(tmp_path):
    """P6-16: MIN comments are read from the raw file; ticked boxes and titles alone are not sent."""
    import json

    from mountain_software import db
    from mountain_software.extract import evaluate, llm

    conn = db.connect(tmp_path / "m.sqlite")
    conn.execute("INSERT INTO regions (region_id, name) VALUES ('r', 'R')")
    for i, comment in enumerate(("The ridge was scoured down to rock on the west side.", "")):
        raw = tmp_path / f"{i}.json"
        raw.write_text(json.dumps({"comments": comment}), encoding="utf-8")
        conn.execute("""INSERT INTO min_submissions (submission_id, observed_utc, lat, lon, region_id, title, url, obs_types,
                            wind_json, raw_path, fetched_utc, method_version)
                        VALUES (?, '2026-12-20T19:00:00Z', 52, -117, 'r', 'T', ?, '[]', '{}', ?, 'x', 'x')""",
                     (str(i), f"https://avalanche.ca/m/{i}", str(raw)))

    class Model:
        model = "fake"

        def ask(self, text):
            return {"facts": [{"label": "scoured", "quote": "scoured down to rock", "aspect": "W", "place": ""}]}

    rep = llm.run(conn, Model(), llm.texts(conn, tmp_path, ("min",)))
    assert (rep.read, rep.kept) == (1, 1)
    assert llm.run(conn, Model(), llm.texts(conn, tmp_path, ("min",))).read == 0
    assert evaluate.compare(conn)["texts_llm_only"] == 1
    assert evaluate._llm(conn)[0]["link"] == "https://avalanche.ca/m/0"


def test_earlier_reads_survive_the_new_tables(tmp_path):
    import sqlite3

    from mountain_software import db

    conn = sqlite3.connect(tmp_path / "old.sqlite")
    for n, sql in enumerate(db.MIGRATIONS[:21], 1):
        conn.executescript(f"BEGIN;{sql};PRAGMA user_version={n};COMMIT;")
    conn.execute("""INSERT INTO llm_reads (read_id, kind, ref, text_sha256, model, prompt_version, read_utc, status)
                    VALUES (7, 'capture', '1', 's', 'm', 'p', 'u', 'ok')""")
    conn.execute("INSERT INTO llm_facts (read_id, kind, ref, label, quote, method_version) VALUES (7, 'capture', '1', 'loaded', 'q', 'v')")
    conn.commit()
    conn.close()
    new = db.connect(tmp_path / "old.sqlite")
    assert new.execute("SELECT read_id FROM llm_facts").fetchone()[0] == 7
    new.execute("DELETE FROM llm_reads")
    assert new.execute("SELECT COUNT(*) FROM llm_facts").fetchone()[0] == 0
