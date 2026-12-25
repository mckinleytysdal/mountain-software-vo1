"""The scoring at its edges: time zones, hours nobody could know yet, and nothing to weigh."""

import json
import math
from datetime import UTC, datetime, timedelta, timezone

import pytest

from mountain_software.exposure import index as ex
from test_exposure_pipeline import ready  # noqa: F401  (pytest fixture)
from test_terrain_pipeline import setup  # noqa: F401  (pytest fixture)

T0 = datetime(2026, 1, 10, tzinfo=UTC)
P = ex.ExposureParams()
LOW = ex.ExposureParams(transport_threshold_kmh=1.0)
AS_OF = datetime(2026, 10, 16, 6, tzinfo=UTC)
MOUNTAIN = timezone(timedelta(hours=-6))


def hour(h, wind=50.0, wind_from=270.0, snow=0.0):
    return ex.HourlyWeather(T0 + timedelta(hours=h), wind, wind_from, snow, "single_run", T0)


# --- time zones -------------------------------------------------------------------------------

def test_the_same_moment_in_another_time_zone_gives_the_same_scores(ready):  # noqa: F811
    """Local time used to be written with a Z after it: a window six hours off, without a warning."""
    utc = ex.route_exposure(ready, "cone_walk", AS_OF, LOW)
    local = ex.route_exposure(ready, "cone_walk", AS_OF.astimezone(MOUNTAIN), LOW)
    assert local.points == utc.points and local.data_age_hours == utc.data_age_hours
    ex.store_exposure(ready, local)
    stored = ready.execute("SELECT DISTINCT as_of_utc, window_start_utc, window_end_utc FROM exposure_scores").fetchall()
    assert [tuple(r) for r in stored] == [("2026-10-16T06:00:00Z", "2026-10-13T06:00:00Z", "2026-10-16T06:00:00Z")]


def test_a_time_without_a_zone_is_refused(ready):  # noqa: F811
    naive = AS_OF.replace(tzinfo=None)
    with pytest.raises(ValueError, match="time zone"):
        ex.route_exposure(ready, "cone_walk", naive, LOW)
    with pytest.raises(ValueError, match="time zone"):
        ex.best_available_weather(ready, 1, naive, naive, naive)
    with pytest.raises(ValueError, match="time zone"):
        ex.default_as_of(ready, now=naive)


# --- hours that were not known, or not there --------------------------------------------------

def test_a_window_before_any_weather_has_no_score_not_a_zero(ready):  # noqa: F811
    res = ex.route_exposure(ready, "cone_walk", datetime(2020, 1, 1, tzinfo=UTC), LOW)
    assert all(p.m1_net is None and p.b0_leeward_fraction is None and p.hours_used == 0 for p in res.points)
    assert res.newest_issue_time is None and res.data_age_hours is None and res.stitched_fraction == 1.0
    ex.store_exposure(ready, res)
    raw = ready.execute("SELECT COUNT(raw_score), COUNT(relative_index) FROM exposure_scores").fetchone()
    assert tuple(raw) == (0, 0)


def test_weather_after_the_as_of_time_never_counts(ready):  # noqa: F811
    cell = ready.execute("SELECT MIN(cell_id) FROM weather_cells").fetchone()[0]
    end = AS_OF + timedelta(hours=48)
    ahead = ex.best_available_weather(ready, cell, AS_OF, end, AS_OF)  # a look ahead uses forecasts, but only known ones
    assert ahead and all(w.product == "single_run" for w in ahead)
    assert max(w.issue_time for w in ahead) + timedelta(hours=P.publication_lag_hours) <= AS_OF


def test_default_as_of_ignores_runs_from_the_future(ready):  # noqa: F811
    early = datetime(2026, 10, 15, 6, tzinfo=UTC)
    as_of, why = ex.default_as_of(ready, now=early)
    assert as_of == early and "2026-10-15 00:00" in why


# --- nothing to weigh -------------------------------------------------------------------------

def test_missing_values_are_not_zeros():
    calm = ex.score_point([hour(1, wind=0.0)], 90.0, {270.0: 20.0}, P)
    assert (calm.m1_net, calm.hours_used) == (0.0, 1)  # measured calm: nothing moved
    for w in (hour(1, wind=None), hour(1, wind_from=None)):
        r = ex.score_point([w], 90.0, {270.0: 20.0}, P)
        assert (r.m1_net, r.b0_leeward_fraction, r.hours_used) == (None, None, 0)
    assert ex.score_point([], 90.0, {270.0: 20.0}, P).m1_net is None


def test_a_point_without_aspect_or_sx():
    flat = ex.score_point([hour(1)], None, {270.0: 20.0}, P)
    assert flat.b0_leeward_fraction is None and flat.m1_net > 0  # flat ground has shelter but no leeward side
    no_sx = ex.score_point([hour(1)], 90.0, {}, P)
    assert no_sx.b0_leeward_fraction == 1.0 and no_sx.m1_net == 0.0


def test_missing_snowfall_counts_as_none_fallen():
    assert ex.score_point([hour(1, snow=None)], 90.0, {270.0: 20.0}, P) == ex.score_point([hour(1, snow=0.0)], 90.0, {270.0: 20.0}, P)


def test_fresh_snow_is_remembered_for_its_hours_and_no_longer():
    """The project's only fading of old weather: snow counts as fresh for 72 h, then drops out (D76: no decay curve)."""
    scored = [hour(100)]
    old = ex.score_point(scored, 90.0, {270.0: 20.0}, P, [hour(28, snow=20.0)])  # exactly 72 h before: out
    fresh = ex.score_point(scored, 90.0, {270.0: 20.0}, P, [hour(29, snow=20.0)])  # 71 h before: in
    none = ex.score_point(scored, 90.0, {270.0: 20.0}, P)
    assert old.m1_net == none.m1_net
    assert fresh.m1_net == pytest.approx(none.m1_net / P.old_snow_supply)  # full supply is 1, old snow alone 0.2


def test_ranks_with_gaps_ties_and_odd_numbers():
    assert ex.relative_rank([]) == []
    assert ex.relative_rank([None, None]) == [None, None]
    assert ex.relative_rank([2.0, 2.0]) == [None, None]  # nothing to rank
    assert ex.relative_rank([1.0, None, math.nan, math.inf, 3.0]) == [0.0, None, None, None, 1.0]


@pytest.mark.parametrize("bad", [
    {"transport_threshold_kmh": 0.0}, {"transport_threshold_kmh": -5.0}, {"transport_threshold_kmh": math.nan},
    {"fresh_snow_full_cm": 0.0}, {"window_hours": 0}, {"fresh_snow_hours": -1}, {"old_snow_supply": 1.5},
    {"transport_exponent": 0.0}, {"b0_half_window_deg": 200.0}, {"publication_lag_hours": -1.0}, {"wind_level": "500hPa"},
])
def test_settings_that_cannot_work_are_refused_at_once(bad):
    with pytest.raises(ValueError, match=next(iter(bad))):
        ex.ExposureParams(**bad)


# --- storing ----------------------------------------------------------------------------------

def test_stored_rows_say_how_they_were_made(ready):  # noqa: F811
    ex.store_exposure(ready, ex.route_exposure(ready, "cone_walk", AS_OF, LOW))
    row = ready.execute("SELECT method_version, inputs_json, detail_json FROM exposure_scores WHERE method = 'M1' LIMIT 1").fetchone()
    inputs, detail = json.loads(row[1]), json.loads(row[2])
    assert row[0] == ex.M1_VERSION and inputs["params"]["transport_threshold_kmh"] == 1.0
    assert set(detail) == {"loading", "scour", "hours_used", "hours_stitched"}


def test_one_target_that_breaks_does_not_stop_the_others(ready, monkeypatch):  # noqa: F811
    ready.execute("INSERT INTO peaks (peak_id, name, region_id) SELECT 'odd', 'Odd', region_id FROM regions LIMIT 1")
    monkeypatch.setattr(ex, "route_exposure", lambda *a: (_ for _ in ()).throw(TypeError("odd value")))
    rows = ex.score_all(ready, AS_OF)
    assert rows and all("TypeError" in r["error"] for r in rows if r["kind"] == "route")
