"""Module 4 maths on hand-made inputs."""

from datetime import UTC, datetime, timedelta

import math

import pytest

from mountain_software.exposure import index as ex
from mountain_software.geo import angular_difference_deg

T0 = datetime(2026, 10, 16, 0, tzinfo=UTC)
P = ex.ExposureParams()


def hours(n, speed, wind_from, snow=0.0, product="single_run"):
    return [ex.HourlyWeather(T0 + timedelta(hours=i), speed, wind_from, snow, product, T0 if product == "single_run" else None) for i in range(n)]


def test_b0_leeward_is_downwind_and_circular():
    assert ex.b0_leeward(90, 270, 45) is True  # west wind, east-facing slope
    assert ex.b0_leeward(270, 270, 45) is False  # facing into the wind
    assert ex.b0_leeward(10, 170, 45) is True  # downwind 350, aspect 10: 20° apart across north
    assert ex.b0_leeward(None, 270, 45) is None
    assert ex.b0_leeward(90, None, 45) is None


def test_transport_zero_below_threshold_and_grows_fast():
    assert ex.transport_potential(20, 25, 4) == 0
    assert ex.transport_potential(None, 25, 4) == 0
    assert ex.transport_potential(25, 25, 4) == 0
    assert ex.transport_potential(50, 25, 4) == pytest.approx(15.0)  # 2^4 - 1
    assert ex.transport_potential(75, 25, 4) == pytest.approx(80.0)  # 3^4 - 1


def test_snow_supply_bounds():
    assert ex.snow_supply(0, 20, 0.2) == pytest.approx(0.2)
    assert ex.snow_supply(10, 20, 0.2) == pytest.approx(0.6)
    assert ex.snow_supply(100, 20, 0.2) == pytest.approx(1.0)


def test_sx_interpolation_across_north():
    sx = {0.0: 10.0, 10.0: 20.0, 350.0: -10.0}
    assert ex.sx_for_direction(sx, 5.0) == pytest.approx(15.0)
    assert ex.sx_for_direction(sx, 355.0) == pytest.approx(0.0)
    assert ex.sx_for_direction({}, 5.0) is None


def test_m1_sheltered_point_loads_exposed_point_scours():
    wx = hours(24, 50, 270, snow=1.0)
    sheltered = ex.score_point(wx, 90, {270.0: 15.0, 260.0: 15.0, 280.0: 15.0}, P)
    assert P.sx_dmax_m == 300.0
    exposed = ex.score_point(wx, 270, {270.0: -15.0, 260.0: -15.0, 280.0: -15.0}, P)
    assert sheltered.m1_loading > 0 and sheltered.m1_scour == 0
    assert exposed.m1_scour > 0 and exposed.m1_loading == 0
    assert sheltered.b0_leeward_fraction == 1.0 and exposed.b0_leeward_fraction == 0.0


def test_m1_zero_when_calm_even_if_sheltered():
    r = ex.score_point(hours(24, 10, 270, snow=2.0), 90, {270.0: 20.0}, P)
    assert r.m1_net == 0 and r.hours_used == 24


def test_m1_counts_stitched_hours():
    r = ex.score_point(hours(5, 40, 270, product="historical_stitched"), 90, {270.0: 5.0}, P)
    assert r.hours_stitched == 5


def test_relative_rank():
    assert ex.relative_rank([3.0, 1.0, 2.0]) == [1.0, 0.0, 0.5]
    assert ex.relative_rank([1.0, 1.0]) == [None, None]  # nothing to rank
    assert ex.relative_rank([1.0, 1.0, 2.0]) == [0.25, 0.25, 1.0]
    assert ex.relative_rank([None, 2.0]) == [None, 0.5]
    assert ex.relative_rank([None]) == [None]


def test_blend_weight_and_vector_mix():
    assert ex.blend_weight(2000, 2000, 3000) == 0.0
    assert ex.blend_weight(2500, 2000, 3000) == 0.5
    assert ex.blend_weight(3500, 2000, 3000) == 1.0
    assert ex.blend_weight(None, 2000, 3000) is None
    w = ex.HourlyWeather(T0, None, None, 0.0, "single_run", T0, speed_10m=10.0, from_10m=350.0,
                         speed_700=10.0, from_700=10.0, z_700_m=3000.0)
    mid = ex.blend_for_height([w], 2500.0, 2000.0)[0]
    assert angular_difference_deg(mid.wind_from_deg, 0.0) < 1e-6  # not 180
    assert mid.wind_speed_kmh == pytest.approx(10 * math.cos(math.radians(10)))
    top = ex.blend_for_height([w], 3200.0, 2000.0)[0]
    assert top.wind_speed_kmh == pytest.approx(10.0) and top.wind_from_deg == pytest.approx(10.0)


def both_levels(h, z_700=3000.0, snow=0.0, **kw):
    return ex.HourlyWeather(T0 + timedelta(hours=h), None, None, snow, "single_run", T0, **{
        "speed_10m": 30.0, "from_10m": 270.0, "speed_700": 60.0, "from_700": 300.0, "z_700_m": z_700, **kw})


def test_700hpa_below_the_model_ground_uses_the_10m_wind():
    """Deep low over a high cell: no air exists at that level, so the hour is kept with the 10 m wind (D87)."""
    assert ex.blend_weight(3456, 2900, 2843) == 0.0
    low = ex.blend_for_height([both_levels(1, z_700=2843.0)], 3456.0, 2900.0)[0]
    assert low.wind_speed_kmh == pytest.approx(30.0) and low.wind_from_deg == pytest.approx(270.0)


def test_equal_hours_blanks_what_not_every_cell_has():
    full = [both_levels(h, snow=1.0) for h in range(-2, 5)]
    gaps = [both_levels(h, snow=None if h == -1 else 1.0, speed_10m=None if h == 2 else 30.0) for h in range(-2, 4)]
    empty = [both_levels(h, speed_700=None) for h in range(-2, 5)]
    out = ex.equal_hours({1: full, 2: gaps, 3: empty}, {1: 2000.0, 2: 2000.0, 3: 2000.0}, T0, "blend")
    at = lambda ws, ok: [round((w.valid_time - T0).total_seconds() / 3600) for w in ws if ok(w)]  # noqa: E731
    wind = lambda w: ex.has_wind(w, 2000.0, "blend") and w.valid_time > T0  # noqa: E731
    assert at(out[1], wind) == at(out[2], wind) == [1, 3]  # hour 2 lacks wind, hour 4 lacks a row in cell 2
    assert at(out[3], wind) == []  # and the empty cell held nobody back
    snow = lambda w: w.snowfall_cm is not None  # noqa: E731
    assert at(out[1], snow) == at(out[2], snow) == [-2, 0, 1, 2, 3]
    assert full[4].speed_10m == 30.0  # the input is not changed


def test_no_usable_wind_is_none_and_not_zero():
    r = ex.score_point([both_levels(1)], 90, {270.0: 20.0}, P)  # no wind chosen for the point yet
    assert r.m1_net is None and r.hours_used == 0
