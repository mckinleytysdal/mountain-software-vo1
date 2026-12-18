"""P3-04: other people's trip reports as links plus hand-extracted facts. Made-up report, no network."""

from datetime import UTC, date, datetime

import pytest

from mountain_software import db
from mountain_software.health.coverage import coverage
from mountain_software.observations import report_links as rl
from mountain_software.observations.schema import ObservationError, load_file, parse_observation
from mountain_software.routes import DEFAULT_MANIFEST, load_all

URL = "https://example.org/trip-reports/victoria-north-dec"


def args(**kw):
    base = dict(url=URL, author="A. Climber", trip_date=date(2026, 12, 5), peak_id="victoria_north",
                summary="Report says the east side of the NE ridge was loaded above the col.",
                facts={"wind_effect": "loaded", "landform": "ridge", "aspect_deg": 90}, quote="East side pillowed and stiff.",
                published=date(2026, 12, 7))
    return {**base, **kw}


@pytest.mark.parametrize("url", ["", "   ", "example.org/report", "ftp://example.org/x", "https://"])
def test_report_without_a_url_is_refused(url):
    with pytest.raises(ObservationError, match="needs its link"):
        rl.report_fields(**args(url=url))


def test_quote_over_200_characters_is_refused(tmp_path):
    with pytest.raises(ObservationError, match="201 characters"):
        rl.add_report_link(None, tmp_path, **args(quote="x" * 201))
    assert not tmp_path.exists() or list(tmp_path.iterdir()) == []
    assert rl.report_fields(**args(quote="x" * 200))["evidence"][0]["text"] == "x" * 200


def test_schema_also_refuses_long_quotes_in_hand_written_files():
    fields = rl.report_fields(**args())
    fields["obs_key"] = "k"
    fields["evidence"][0]["text"] = "y" * 250
    with pytest.raises(ObservationError, match="keep it to 200"):
        parse_observation(fields)


def test_unknown_fact_and_missing_author_or_peak_are_refused():
    with pytest.raises(ObservationError, match="unknown fact"):
        rl.report_fields(**args(facts={"danger": "high"}))
    with pytest.raises(ObservationError, match="author"):
        rl.report_fields(**args(author=" "))
    with pytest.raises(ObservationError, match="peak"):
        rl.report_fields(**args(peak_id=""))


def test_stored_as_low_confidence_observation_with_link_evidence(tmp_path):
    conn = db.connect(tmp_path / "m.sqlite")
    load_all(conn, DEFAULT_MANIFEST)
    path = rl.add_report_link(conn, tmp_path / "reports", **args())
    (o,) = load_file(path)
    assert (o.source_type, o.confidence, o.time_precision, o.wind_effect) == ("other_report", "low", "day", "loaded")
    assert o.observed_at_utc == datetime(2026, 12, 5, 6, 0, tzinfo=UTC)  # local midnight, Alberta Time (UTC-6)
    assert o.published_at_utc > o.observed_at_utc
    row = conn.execute("SELECT source_type, peak_id, confidence FROM observations").fetchone()
    assert tuple(row) == ("other_report", "victoria_north", "low")
    ev = conn.execute("SELECT kind, url, text, author FROM observation_evidence").fetchone()
    assert tuple(ev) == ("link", URL, "East side pillowed and stiff.", "A. Climber")


def test_stored_rows_show_in_status_counts(tmp_path):
    conn = db.connect(tmp_path / "m.sqlite")
    load_all(conn, DEFAULT_MANIFEST)
    rl.add_report_link(conn, tmp_path / "reports", **args())
    rl.add_report_link(conn, tmp_path / "reports", **args(facts={"wind_effect": "unknown"}, quote=""))
    rows = {r.peak_id: r for r in coverage(conn, datetime(2026, 12, 18, tzinfo=UTC)) if r.kind == "summit_grid"}
    assert rows["victoria_north"].observations == 2
    assert rows["victoria_north"].labelled_observations == 1


def test_reports_folder_is_git_ignored():
    import subprocess
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    assert subprocess.run(["git", "check-ignore", "-q", "data/observations/reports/x.toml"], cwd=root).returncode == 0


def test_report_and_own_observation_on_the_same_day_do_not_collide(tmp_path):
    from mountain_software.observations import form

    conn = db.connect(tmp_path / "m.sqlite")
    load_all(conn, DEFAULT_MANIFEST)
    own = form.write_observation({"source_type": "own_field", "observer": "Me", "time_precision": "day",
                                  "observed_at": form.local_time(date(2026, 12, 5), datetime.min.time()),
                                  "confidence": "high", "peak_id": "victoria_north", "sentence": "My own."},
                                 tmp_path / "own")
    rep = rl.add_report_link(conn, tmp_path / "reports", **args())
    from mountain_software.observations.store import store_observations
    store_observations(conn, load_file(own))
    assert rep.name.startswith("report-2026-12-05-victoria-north-")
    assert conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0] == 2
