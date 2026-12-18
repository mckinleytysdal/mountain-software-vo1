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
