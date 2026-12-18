"""P3-01: observation form helpers. Round trip dict -> TOML -> parse_observation keeps every field."""

import tomllib
from dataclasses import asdict
from datetime import UTC, date, datetime, time, timedelta, timezone

import pytest

from mountain_software import cli
from mountain_software.observations import form
from mountain_software.observations.schema import ObservationError, load_file, parse_observation

MST = timezone(timedelta(hours=-7))


def full_fields() -> dict:
    """Every field the template has, filled."""
    return {
        "obs_key": "2026-12-01-victoria-north-1",
        "source_type": "own_field",
        "observer": "Test Observer",
        "observed_at": datetime(2026, 12, 1, 9, 30, tzinfo=MST),
        "time_precision": "exact",
        "confidence": "high",
        "published_at": datetime(2026, 12, 2, 20, 0, tzinfo=MST),
        "peak_id": "victoria_north",
        "route_id": "north_victoria",
        "lat": 51.3901,
        "lon": -116.2802,
        "elev_m": 3150,
        "landform": "ridge",
        "aspect_deg": 90,
        "location_note": 'NE ridge, "east" side \\ above the col',
        "forecast_source": "Avalanche Canada Lake Louise",
        "forecast_issue": datetime(2026, 11, 30, 16, 0, tzinfo=MST),
        "wind_speed_kmh": 30.5,
        "wind_from_deg": 270,
        "wind_method": "estimated",
        "wind_kind": "sustained",
        "air_temp_c": -12.0,
        "precip_type": "none",
        "cloud": "few",
        "visibility": "good",
        "surface_type": "wind_slab",
        "penetration_cm": 15,
        "penetration_mode": "boot",
        "new_snow_cm": 5,
        "transport_signs": ["plumes", "cornices"],
        "wind_effect": "loaded",
        "avalanche_seen": True,
        "avalanche_aspect_deg": 45,
        "avalanche_elev_m": 2900,
        "avalanche_size": 1.5,
        "avalanche_type": "wind slab",
        "avalanche_age": "fresh, under 24 h",
        "avalanche_trigger": "natural",
        "bergschrund": "bridged",
        "bridge_quality": "thick, firm",
        "photo_files": ["IMG_1234.jpg"],
        "is_negative": False,
        "needs_review": False,
        "sentence": "Fresh cornices on the east side; boot-deep slab.\nSecond line, é accent.",
        "evidence": [{"kind": "quote", "text": "Fresh cornices, boot-deep slab.", "author": "Test Observer"}],
    }


def test_round_trip_keeps_every_field():
    fields = full_fields()
    assert set(fields) - {"evidence"} == set(form.FIELD_ORDER)  # the test really covers every field
    text = form.to_toml(fields)
    (entry,) = tomllib.loads(text)["observations"]
    assert asdict(parse_observation(entry)) == asdict(parse_observation(fields))
    assert entry["location_note"] == fields["location_note"] and entry["sentence"] == fields["sentence"]


def test_empty_values_are_left_out():
    fields = {**full_fields(), "lat": None, "lon": None, "transport_signs": [], "cloud": ""}
    text = form.to_toml(fields)
    assert "lat =" not in text and "transport_signs" not in text and "cloud" not in text


def test_local_time_follows_alberta_rules():
    # MST (-07:00) in winter until 2026; MDT (-06:00) in summer; from 1 Nov 2026 Alberta stays on
    # UTC-6 all year ("Alberta Time", tzdata 2026f).
    assert form.local_time(date(2025, 12, 1), time(9, 30)).utcoffset() == timedelta(hours=-7)
    assert form.local_time(date(2026, 7, 1), time(9, 30)).utcoffset() == timedelta(hours=-6)
    assert form.local_time(date(2026, 12, 1), time(9, 30)).utcoffset() == timedelta(hours=-6)
    with pytest.raises(ObservationError, match="time zone"):
        form.local_time(date(2026, 7, 1), time(9, 30), "Mars/Olympus")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"observed_at": datetime(2026, 12, 1, 9, 30)}, "no time zone"),
        ({"landform": "cliff"}, "landform: 'cliff' is not one of ridge"),
        ({"wind_effect": "lots"}, "wind_effect"),
        ({"sentence": ""}, "missing required field 'sentence'"),
        ({"lat": 123.0}, "lat: 123.0 is outside"),
        ({"source_type": "other_report", "evidence": []}, "needs a link"),
        ({"typo_field": 1}, "unknown field"),
    ],
)
def test_invalid_input_is_refused_and_nothing_is_written(tmp_path, change, message):
    with pytest.raises(ObservationError, match=message):
        form.write_observation({**full_fields(), **change}, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_write_names_files_and_never_overwrites(tmp_path):
    fields = {k: v for k, v in full_fields().items() if k != "obs_key"}
    p1 = form.write_observation(fields, tmp_path)
    p2 = form.write_observation(fields, tmp_path)
    assert (p1.name, p2.name) == ("2026-12-01-victoria-north-1.toml", "2026-12-01-victoria-north-2.toml")
    (o1,), (o2,) = load_file(p1), load_file(p2)
    assert (o1.obs_key, o2.obs_key) == ("2026-12-01-victoria-north-1", "2026-12-01-victoria-north-2")


def test_file_name_uses_the_local_date_not_utc(tmp_path):
    late = {**full_fields(), "observed_at": datetime(2026, 12, 1, 22, 0, tzinfo=MST)}  # 05:00 UTC next day
    del late["obs_key"]
    assert form.write_observation(late, tmp_path).name.startswith("2026-12-01-")


def test_written_file_loads_with_the_cli(tmp_path, capsys):
    path = form.write_observation(full_fields(), tmp_path / "own")
    db_path = tmp_path / "m.sqlite"
    assert cli.main(["--db", str(db_path), "obs", "load", str(path)]) == 0
    assert "1 observations" in capsys.readouterr().out
    import sqlite3

    row = sqlite3.connect(db_path).execute("SELECT obs_key, wind_effect, observed_at_utc FROM observations").fetchone()
    assert row == ("2026-12-01-victoria-north-1", "loaded", "2026-12-01T16:30:00Z")


def test_own_folder_is_git_ignored():
    import subprocess
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    assert subprocess.run(["git", "check-ignore", "-q", "data/observations/own/x.toml"], cwd=root).returncode == 0


def test_check_matches_loader():
    o = form.check({**full_fields(), "lat": None})
    assert o.lat is None and o.observed_at_utc == datetime(2026, 12, 1, 16, 30, tzinfo=UTC)
