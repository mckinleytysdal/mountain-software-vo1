"""The multipage Streamlit app (P5-01), driven with Streamlit's AppTest. Skipped when streamlit is not installed."""

import json
from pathlib import Path

import pytest

st_testing = pytest.importorskip("streamlit.testing.v1")
ROOT = Path(__file__).resolve().parents[1]
HOME = str(ROOT / "app/Home.py")
PAGES = ["1_Overview.py", "2_Peak.py", "3_Input.py", "4_Research.py", "5_Data_health.py", "6_Decisions.py",
         "7_Search.py", "8_Topo_map.py"]


def _app(db_path, page=None, **state):
    at = st_testing.AppTest.from_file(HOME, default_timeout=90)
    at.session_state["db"] = str(db_path)
    for k, v in state.items():
        at.session_state[k] = v
    at.run()
    assert not at.exception, at.exception
    if page:
        at.switch_page(f"pages/{page}").run()
    return at


@pytest.fixture
def fixture_db(tmp_path):
    """Real peaks and the cleared North Victoria route, plus one made-up MIN report with a candidate."""
    from mountain_software import db
    from mountain_software.labels import candidates as lc
    from mountain_software.routes import DEFAULT_MANIFEST, load_all

    path = tmp_path / "m.sqlite"
    conn = db.connect(path)
    load_all(conn, DEFAULT_MANIFEST)
    raw = tmp_path / "s.json"
    raw.write_text(json.dumps({"observations": {"quick": {"comment": "Wind slab on the east side."}}}), encoding="utf-8")
    conn.execute("""INSERT INTO min_submissions VALUES ('a', '2026-01-10T07:00:00Z', NULL, 51.38506, -116.31259,
                    'lake_louise', 'Report a', 'https://avalanche.ca/mountain-information-network/submissions/a',
                    'someone', 'quick', '{}', 0, ?, '2026-12-18T00:00:00Z', 't')""", (str(raw),))
    conn.commit()
    lc.propose(conn)
    return path


@pytest.mark.parametrize("page", [None, *PAGES])
def test_every_page_on_an_empty_database_shows_guidance_not_a_traceback(tmp_path, page):
    at = _app(tmp_path / "empty.sqlite", page)
    assert not at.exception
    if page in (None, "1_Overview.py", "2_Peak.py"):
        assert any("This database is empty" in i.value for i in at.info)


@pytest.mark.parametrize("page", [None, *PAGES])
def test_every_page_with_a_fixture_database(fixture_db, page):
    at = _app(fixture_db, page)
    assert not at.exception
    text = " ".join(c.value for c in at.caption)
    assert "not a hazard rating" in text and "avalanche.ca/forecasts" in text  # footer on every page


def test_peak_page_shows_brief_and_official_link(fixture_db):
    at = _app(fixture_db, "2_Peak.py")
    md = " ".join(m.value for m in at.markdown)
    assert "Conditions brief: victoria_north" in md
    assert "Official forecast:" in md and "avalanche.ca/forecasts" in md


def test_database_choice_survives_page_changes(fixture_db):
    at = _app(fixture_db, "2_Peak.py")
    at.switch_page("pages/6_Decisions.py").run()
    assert at.session_state["db"] == str(fixture_db) and not at.exception


def test_observation_form_saves_and_refuses(fixture_db, tmp_path):
    from mountain_software import db

    at = _app(fixture_db, "3_Input.py", obs_folder=str(tmp_path / "own"))
    save = lambda: next(b for b in at.button if b.label == "Check and save")  # noqa: E731
    save().click().run()
    assert any("Not saved: missing required field 'sentence'" in e.value for e in at.error)
    assert not (tmp_path / "own").exists()
    at.text_area(key="f_sentence").set_value("Fresh cornices on the east side of the ridge.")
    at.radio(key="f_wind_effect").set_value("loaded")
    at.selectbox(key="f_peak").set_value("victoria_north")
    save().click().run()
    assert not at.exception and not at.error
    (path,) = list((tmp_path / "own").iterdir())
    row = db.connect(fixture_db).execute("SELECT obs_key, wind_effect, peak_id FROM observations").fetchone()
    assert tuple(row) == (path.stem, "loaded", "victoria_north")


def test_report_link_form_refuses_missing_url_and_saves(fixture_db, tmp_path):
    from mountain_software import db

    at = _app(fixture_db, "3_Input.py", report_folder=str(tmp_path / "reports"))
    save = lambda: next(b for b in at.button if b.label == "Check and save the link")  # noqa: E731
    save().click().run()
    assert any("needs its link" in e.value for e in at.error)
    at.text_input(key="l_url").set_value("https://example.org/report")
    at.text_input(key="l_author").set_value("A. Climber")
    at.text_area(key="l_summary").set_value("East side loaded above the col.")
    at.selectbox(key="l_effect").set_value("loaded")
    save().click().run()
    assert not at.exception and any("Saved and loaded: report-" in m.value for m in at.success)
    row = db.connect(fixture_db).execute("SELECT source_type, wind_effect, confidence FROM observations").fetchone()
    assert tuple(row) == ("other_report", "loaded", "low")


def test_label_review_accepts_and_promotes(fixture_db):
    from mountain_software import db

    at = _app(fixture_db, "3_Input.py")
    assert any("Wind slab on the east side" in m.value for m in at.markdown)
    next(b for b in at.button if b.label == "Accept").click().run()
    assert not at.exception
    assert any("Nothing left to review" in m.value for m in at.success)
    assert db.connect(fixture_db).execute("SELECT wind_effect FROM observations WHERE obs_key = 'min-a'").fetchone()[0] == "loaded"


def test_add_route_needs_a_file(fixture_db):
    # File upload widgets cannot be driven by AppTest; the upload logic is tested in test_route_upload.py.
    at = _app(fixture_db, "3_Input.py")
    next(b for b in at.button if b.label == "Check and add").click().run()
    assert any("choose a GPX file" in e.value for e in at.error)


def test_data_health_keeps_the_run_buttons(fixture_db):
    at = _app(fixture_db, "5_Data_health.py")
    labels = {b.label for b in at.button}
    assert {"Load routes", "Weather cells", "Avalanche Canada forecasts", "Ridge-top stations", "Evaluate B0 vs M1",
            "Run tests"} <= labels


def test_search_page_finds_the_min_quote(fixture_db):
    at = _app(fixture_db, "7_Search.py", search_q="wind slab")
    assert not at.exception
    assert any("Report a" in m.value for m in at.markdown)
    assert any("[Wind] [slab]" in c.value for c in at.caption)


def test_pages_hold_no_sql():
    for path in [ROOT / "app/Home.py", ROOT / "app/common.py", *(ROOT / "app/pages").glob("*.py")]:
        text = path.read_text(encoding="utf-8")
        assert "conn.execute(" not in text and "SELECT " not in text, path.name


def test_old_entry_point_still_runs(tmp_path):
    at = st_testing.AppTest.from_file(str(ROOT / "app/streamlit_app.py"), default_timeout=60)
    at.session_state["db"] = str(tmp_path / "e.sqlite")
    at.run()
    assert not at.exception and any("This database is empty" in i.value for i in at.info)


def test_peak_page_has_map_and_exact_legend(fixture_db):
    from mountain_software.viewer.route_map import LEGEND

    at = _app(fixture_db, "2_Peak.py")
    assert any(LEGEND in m.value for m in at.markdown)
    assert len(at.get("deck_gl_json_chart")) == 1


def test_peak_page_reads_link_parameters(fixture_db):
    at = st_testing.AppTest.from_file(HOME, default_timeout=90)
    at.session_state["db"] = str(fixture_db)
    at.run()
    at.switch_page("pages/2_Peak.py")
    at.query_params["peak"] = "sir_douglas"
    at.query_params["as_of"] = "2026-11-09T18"
    at.run()
    assert not at.exception
    assert at.selectbox(key="pk_peak").value == "sir_douglas" and at.number_input(key="pk_hour").value == 18
    assert any("Conditions brief: sir_douglas, as of 2026-11-09T18:00:00Z" in m.value for m in at.markdown)


def test_relative_database_path_is_read_from_the_repository():
    import sys

    sys.path.insert(0, str(ROOT / "app"))
    from common import resolve

    assert resolve("data/processed/x.sqlite") == ROOT / "data/processed/x.sqlite"


def test_peak_page_meteogram_hour_slider_and_profile(fixture_db):
    """P6-07b: four-model meteogram, freezing level against the summit, hour slider, temperature profile."""
    from mountain_software import db
    from mountain_software.weather import multimodel as mm
    from test_multimodel import NOW, FakeApi

    conn = db.connect(fixture_db)
    mm.collect(conn, FakeApi(), raw_dir=fixture_db.parent / "raw", peak_ids=["sir_douglas"], now=NOW)
    conn.close()
    at = st_testing.AppTest.from_file(HOME, default_timeout=90)
    at.session_state["db"] = str(fixture_db)
    at.run()
    at.switch_page("pages/2_Peak.py")
    at.query_params["peak"] = "sir_douglas"
    at.query_params["as_of"] = "2026-12-19T00"
    at.run()
    assert not at.exception
    assert at.select_slider(key="mm_hour").value == "2026-12-19T00:00:00Z"
    caps = " ".join(c.value for c in at.caption)
    assert "Freezing level known for" in caps and "inversion" in caps
    at.select_slider(key="mm_hour").set_value("2026-12-19T02:00:00Z").run()
    assert not at.exception


def test_input_page_captures_a_post(fixture_db, tmp_path):
    at = _app(fixture_db, "3_Input.py", capture_folder=str(tmp_path / "cap"))
    at.text_area(key="c_text").set_value("Invented post. Wind slab on the east side of the col.")
    next(b for b in at.button if b.label == "Capture").click().run()
    assert not at.exception
    assert any("Capture 1 saved" in s.value for s in at.success)
    assert any((tmp_path / "cap").glob("*.txt"))
