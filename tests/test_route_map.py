"""P5-02: exposure map colours and legend."""

import pytest

from mountain_software.viewer import route_map as rm
from test_exposure_pipeline import ready  # noqa: F401  (pytest fixture)
from test_terrain_pipeline import setup  # noqa: F401  (pytest fixture)


@pytest.mark.parametrize("colour", [*rm.PALETTE, rm.NO_RANK])
def test_palette_has_no_green_yellow_orange_red_or_black(colour):
    assert rm.danger_scale_like(colour) is None, colour


@pytest.mark.parametrize(("colour", "family"), [("#2e9e44", "green"), ("#f2e33a", "yellow"), ("#f08a24", "orange"),
                                               ("#d7262b", "red"), ("#101010", "black")])
def test_the_checker_catches_danger_scale_colours(colour, family):
    assert rm.danger_scale_like(colour) == family


def test_palette_is_sequential_light_to_dark():
    import colorsys

    values = [colorsys.rgb_to_hsv(*(x / 255 for x in rm.hex_rgb(c)))[2] for c in rm.PALETTE]
    lightness = [sum(rm.hex_rgb(c)) for c in rm.PALETTE]
    assert lightness == sorted(lightness, reverse=True) and len(set(rm.PALETTE)) == 5 and min(values) > 0.2


def test_legend_text_matches_the_wording_rule_exactly():
    assert rm.LEGEND == "relative exposure to potential wind loading (rank within this route and window)"


@pytest.mark.parametrize(("rank", "q"), [(None, None), (0.0, 0), (0.19, 0), (0.2, 1), (0.59, 2), (0.8, 4), (1.0, 4)])
def test_quintiles(rank, q):
    assert rm.quintile(rank) == q
    assert rm.colour_for(rank) == (rm.NO_RANK if q is None else rm.PALETTE[q])


def test_map_points_with_pipeline(ready):  # noqa: F811
    from datetime import UTC, datetime

    from mountain_software.exposure import index as ex

    as_of = datetime(2026, 10, 16, 6, tzinfo=UTC)
    res = ex.route_exposure(ready, "cone_walk", as_of, ex.ExposureParams(transport_threshold_kmh=1.0), allow_stitched=False)
    ex.store_exposure(ready, res)
    pts = rm.map_points(ready, "cone_walk", "2026-10-16T06:00:00Z")
    assert pts and all(p["colour"] in (*rm.PALETTE, rm.NO_RANK) for p in pts)
    assert {"id", "elev_m", "aspect_deg", "landform", "m1", "b0", "data_age_h"} <= set(pts[0])
    assert pts[0]["data_age_h"] == 6.0
    ranked = [p for p in pts if p["m1"] is not None]
    assert ranked and {p["colour"] for p in ranked} <= set(rm.PALETTE)
    deck = rm.deck(pts)
    assert deck.layers[0].type == "ScatterplotLayer"

