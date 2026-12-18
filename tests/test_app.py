"""Smoke test for the local Streamlit app (skipped when streamlit is not installed)."""

from pathlib import Path

import pytest

st_testing = pytest.importorskip("streamlit.testing.v1")
APP = str(Path(__file__).resolve().parents[1] / "app/streamlit_app.py")


def _app(db_path):
    at = st_testing.AppTest.from_file(APP, default_timeout=60)
    at.session_state["db_path"] = str(db_path)
    return at


def test_every_page_renders_on_an_empty_database(tmp_path):
    at = _app(tmp_path / "empty.sqlite").run()
    assert not at.exception
    for page in ["What I think and why", "Explore a route", "Every decision", "Run pipeline"]:
        at.sidebar.radio[0].set_value(page).run()
        assert not at.exception, page


def test_observation_form_saves_and_refuses(tmp_path):
    from mountain_software import db
    from mountain_software.routes import DEFAULT_MANIFEST, load_all

    db_path = tmp_path / "m.sqlite"
    load_all(db.connect(db_path), DEFAULT_MANIFEST)
    at = _app(db_path)
    at.session_state["obs_folder"] = str(tmp_path / "own")
    at.run()
    at.sidebar.radio[0].set_value("Add an observation").run()
    assert not at.exception
    # No sentence: refused in plain words, nothing written.
    at.button[0].click().run()
    assert any("Not saved: missing required field 'sentence'" in e.value for e in at.error)
    assert not (tmp_path / "own").exists()
    at.text_area(key="f_sentence").set_value("Fresh cornices on the east side of the ridge.")
    at.radio(key="f_wind_effect").set_value("loaded")
    at.selectbox(key="f_peak").set_value("victoria_north")
    at.button[0].click().run()
    assert not at.exception and not at.error
    (path,) = list((tmp_path / "own").iterdir())
    row = db.connect(db_path).execute("SELECT obs_key, wind_effect, peak_id FROM observations").fetchone()
    assert tuple(row) == (path.stem, "loaded", "victoria_north")


def test_label_review_page_accepts_and_promotes(tmp_path):
    import json

    from mountain_software import db
    from mountain_software.labels import candidates as lc
    from mountain_software.routes import DEFAULT_MANIFEST, load_all

    db_path = tmp_path / "m.sqlite"
    conn = db.connect(db_path)
    load_all(conn, DEFAULT_MANIFEST)
    raw = tmp_path / "s.json"
    raw.write_text(json.dumps({"observations": {"quick": {"comment": "Wind slab on the east side."}}}), encoding="utf-8")
    conn.execute("""INSERT INTO min_submissions VALUES ('a', '2026-01-10T07:00:00Z', NULL, 51.38506, -116.31259,
                    'lake_louise', 'Report a', 'https://avalanche.ca/mountain-information-network/submissions/a',
                    'someone', 'quick', '{}', 0, ?, '2026-12-18T00:00:00Z', 't')""", (str(raw),))
    conn.commit()
    lc.propose(conn)
    at = _app(db_path).run()
    at.sidebar.radio[0].set_value("Review labels").run()
    assert not at.exception
    assert any("Wind slab on the east side" in m.value for m in at.markdown)
    next(b for b in at.button if b.label == "Accept").click().run()
    assert not at.exception
    assert any("Nothing left to review" in m.value for m in at.success)
    assert db.connect(db_path).execute("SELECT wind_effect FROM observations WHERE obs_key = 'min-a'").fetchone()[0] == "loaded"


def test_label_review_page_on_empty_database(tmp_path):
    at = _app(tmp_path / "empty.sqlite").run()
    at.sidebar.radio[0].set_value("Review labels").run()
    assert not at.exception


def test_add_route_page_renders(tmp_path):
    # File upload widgets cannot be driven by AppTest; the upload logic is tested in test_route_upload.py.
    from mountain_software import db
    from mountain_software.routes import DEFAULT_MANIFEST, load_all

    db_path = tmp_path / "m.sqlite"
    load_all(db.connect(db_path), DEFAULT_MANIFEST)
    at = _app(db_path).run()
    at.sidebar.radio[0].set_value("Add a route").run()
    assert not at.exception
    at.button[0].click().run()
    assert any("choose a GPX file" in e.value for e in at.error)


def test_report_link_form_refuses_missing_url_and_saves(tmp_path):
    from mountain_software import db
    from mountain_software.routes import DEFAULT_MANIFEST, load_all

    db_path = tmp_path / "m.sqlite"
    load_all(db.connect(db_path), DEFAULT_MANIFEST)
    at = _app(db_path)
    at.session_state["report_folder"] = str(tmp_path / "reports")
    at.session_state["obs_folder"] = str(tmp_path / "own")
    at.run()
    at.sidebar.radio[0].set_value("Add an observation").run()
    save = next(b for b in at.button if b.label == "Check and save the link")
    save.click().run()
    assert any("needs its link" in e.value for e in at.error)
    at.text_input(key="l_url").set_value("https://example.org/report")
    at.text_input(key="l_author").set_value("A. Climber")
    at.text_area(key="l_summary").set_value("East side loaded above the col.")
    at.selectbox(key="l_effect").set_value("loaded")
    next(b for b in at.button if b.label == "Check and save the link").click().run()
    assert not at.exception and any("Saved and loaded: report-" in m.value for m in at.success)
    row = db.connect(db_path).execute("SELECT source_type, wind_effect, confidence FROM observations").fetchone()
    assert tuple(row) == ("other_report", "loaded", "low")
