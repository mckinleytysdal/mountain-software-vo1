"""P4-02: template brief. Snapshot tests for three made-up situations, plus checks on every template branch.

To update a snapshot after a deliberate wording change, delete the file in tests/snapshots/ and rerun:
the test writes it again and fails once, so the new text is read before it is accepted.
"""

import re
from dataclasses import replace
from pathlib import Path

import pytest

from mountain_software.conditions import brief as br
from mountain_software.conditions.summary import ConditionsSummary
from test_wording import BANNED

SNAP = Path(__file__).parent / "snapshots"
# The wording test's list, plus the bare verb and rating words a brief must never use either.
EXTRA = re.compile(r"\b(go|danger rating)\b", re.IGNORECASE)

OFFICIAL = {"area_title": "Area A", "issued_utc": "2026-11-09T00:00:00Z", "valid_until_utc": "2026-11-10T00:00:00Z",
            "url": "https://avalanche.ca/forecasts/test-a", "owner": "Parks Canada", "valid_at_as_of": True}
EXPOSURE = {"route_id": "north_victoria", "as_of_utc": "2026-11-09T12:00:00Z", "data_age_hours": 6.0}
TOP = [{"seq": 50 + i, "m1_relative": 0.9 - i / 20, "b0_relative": 0.95 - i / 30, "both_at_least": 0.9 - i / 20,
        "lat": 51.4, "lon": -116.3, "km_along": 12.0 + i / 2} for i in range(5)]


def calm() -> ConditionsSummary:
    return ConditionsSummary(
        peak_id="victoria_north", as_of_utc="2026-11-09T18:00:00Z", cell_id=5, cell_source="summit point",
        summit_elev_m=3388, snowfall_cm={"24h": 0.0, "72h": 0.2, "7d": 1.5}, snowfall_hours={"24h": 24, "72h": 72, "7d": 168},
        wind_hours=72, wind_max_kmh=22.0, wind_mean_kmh=12.5, wind_prevailing_from_deg=255.0, wind_direction_agreement=0.4,
        hours_above_transport=0, temp_min_c=-15.2, temp_max_c=-6.1, newest_run_utc="2026-11-09T12:00:00Z",
        data_age_hours=6.0, exposure_run=EXPOSURE, top_points=TOP, official_forecast=OFFICIAL, caveats=[],
    )


def storm() -> ConditionsSummary:
    return replace(calm(), snowfall_cm={"24h": 11.0, "72h": 24.6, "7d": 30.1}, wind_max_kmh=78.0, wind_mean_kmh=48.0,
                   wind_prevailing_from_deg=262.0, wind_direction_agreement=0.93, hours_above_transport=51,
                   temp_min_c=-14.0, temp_max_c=1.4)


def missing() -> ConditionsSummary:
    return ConditionsSummary(peak_id="sir_douglas", as_of_utc="2026-11-09T18:00:00Z", cell_id=10, cell_source="summit point",
                             summit_elev_m=3406, caveats=["no weather known by this time for this peak's cell",
                                                          "no stored exposure run (B0 and M1) for this peak's routes ending by this time"])


SITUATIONS = {"calm": calm, "storm": storm, "missing": missing}


@pytest.mark.parametrize("name", sorted(SITUATIONS))
def test_snapshot(name):
    text = br.render_brief(SITUATIONS[name]()).markdown
    path = SNAP / f"brief_{name}.md"
    if not path.exists():
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        pytest.fail(f"snapshot {path.name} written; read it, then rerun")
    assert text == path.read_text(encoding="utf-8")


def branch_summaries():
    """Summaries that together reach every template branch."""
    c = calm()
    yield c  # snow_none, wind_light, cold, exposure, official
    yield storm()  # snow_notable, wind_transport with supply, warming
    yield missing()  # every gap branch, official_missing, unknown data age
    yield replace(c, snowfall_cm={"24h": 2.0, "72h": 5.0, "7d": 6.0})  # snow_little
    yield replace(c, hours_above_transport=30, wind_direction_agreement=0.2)  # transport, varying direction, little supply
    yield replace(c, data_age_hours=50.0)  # stale
    yield replace(c, official_forecast={**OFFICIAL, "valid_at_as_of": False})  # expired
    yield replace(c, official_forecast={**OFFICIAL, "issued_utc": None})  # mapped, none issued
    yield replace(c, newest_run_utc=None, data_age_hours=None)  # stitched source wording


def test_every_branch_is_reached():
    kinds = {s.kind for summ in branch_summaries() for s in br.render_brief(summ).sentences}
    assert kinds == {"snow_none", "snow_little", "snow_notable", "wind_light", "wind_transport", "cold", "warming",
                     "exposure", "data", "official", "official_missing", "disclaimer", "gap"}


@pytest.mark.parametrize("summ", list(branch_summaries()), ids=lambda s: f"{s.peak_id}")
def test_every_sentence_has_evidence_and_no_banned_words(summ):
    b = br.render_brief(summ)
    for s in b.sentences:
        assert s.evidence, s.text
        assert all(e.source and e.value for e in s.evidence), s.text
    assert not BANNED.search(b.markdown), BANNED.search(b.markdown)
    assert not EXTRA.search(b.markdown), EXTRA.search(b.markdown)


def test_missing_official_forecast_line():
    b = br.render_brief(missing())
    assert "No official forecast found for this peak at this time; see https://avalanche.ca/forecasts" in b.markdown


def test_brief_always_ends_with_official_line_then_disclaimer():
    for summ in branch_summaries():
        kinds = [s.kind for s in br.render_brief(summ).sentences]
        assert kinds[-2] in ("official", "official_missing") and kinds[-1] == "disclaimer"
        assert "not a hazard rating" in br.render_brief(summ).sentences[-1].text


def test_thresholds_are_recorded_and_change_the_text():
    b = br.render_brief(storm(), br.BriefThresholds(snow_notable_cm=30.0))
    assert b.thresholds["snow_notable_cm"] == 30.0 and b.method_version == "brief-v1"
    assert b.sentences[0].kind == "snow_little" and "with little fresh snow to move" in b.sentences[1].text
    assert "snow_notable_cm': 30.0" in b.markdown


@pytest.mark.parametrize(("deg", "name"), [(0, "N"), (22.4, "N"), (22.5, "NE"), (262, "W"), (337.5, "N"), (359, "N")])
def test_compass(deg, name):
    assert br.compass(deg) == name


def test_cli_brief(tmp_path, capsys):
    from mountain_software import cli

    assert cli.main(["--db", str(tmp_path / "m.sqlite"), "routes", "load"]) == 0
    capsys.readouterr()
    assert cli.main(["--db", str(tmp_path / "m.sqlite"), "conditions", "brief", "--peak", "victoria_north",
                     "--as-of", "2026-11-09T18:00Z"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("**Conditions brief: victoria_north, as of 2026-11-09T18:00:00Z**")
    assert "No official forecast found" in out and "not a hazard rating" in out
