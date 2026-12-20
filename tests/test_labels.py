"""P3-02: rules propose wind-effect labels from MIN reports; a person reviews; accepted ones become observations.

All report text here is made up. No network.
"""

import json
from datetime import UTC, datetime

import pytest

from mountain_software import cli
from mountain_software.labels import candidates as lc
from mountain_software.labels import match as mt
from mountain_software.labels import promote as pr
from mountain_software.labels import rules as rl
from mountain_software.routes import DEFAULT_MANIFEST, load_all

NOW = datetime(2026, 12, 18, 2, tzinfo=UTC)
SUMMIT = (51.38506, -116.31259)  # Victoria North summit point


# ------------------------------------------------------------ rules: positive, negative, negated


CASES = {
    # rule_id: (positive, negative (rule does not apply), negated)
    "text.wind_slab": ("Found a reactive wind slab on the lee side.", "Soft powder everywhere.",
                       "We did not find any wind slab today."),
    "text.wind_loading": ("Obvious cross-loading on the east gullies.", "Loading the car at the trailhead was cold.",
                          "No wind loading below the col."),
    "text.deposit_features": ("Fresh cornices growing on the ridge.", "Corner of the trail was icy.",
                              "There were no cornices on the ridge."),
    "text.scoured": ("The ridge top was scoured to rock.", "Score one for the forecast.",
                     "The ridge was not scoured at all."),
    "text.wind_affected": ("Snow was wind affected above treeline.", "Wind was light all day.",
                           "Without any wind-affected snow to treeline."),
}


@pytest.mark.parametrize("rule_id", sorted(CASES))
def test_text_rule_positive_negative_negated(rule_id):
    rule = rl.RULES[rule_id]
    pos, neg, negated = CASES[rule_id]
    hit = rule.apply(pos)
    assert hit is not None and hit.label == rule.label and hit.rule_id == rule_id
    assert rule.apply(neg) is None
    assert rule.apply(negated) is None


def test_v2_rules_skip_trip_report_prose_that_is_not_snow():
    deposit, scoured = rl.RULES["text.deposit_features"], rl.RULES["text.scoured"]
    for text in ("I drifted off to a listless sleep.", "We were drifting away from the route.",
                 "I forgot my pillow at the car."):
        assert deposit.apply(text) is None, text
    for text in ("Deep snowdrifts filled the gully.", "Snow drifted in behind every rib.", "Wind pillows below the col."):
        assert deposit.apply(text) is not None, text
    for text in ("I stripped a layer at the col.", "We stripped down to t-shirts in the sun.", "Stripped off my shell."):
        assert scoured.apply(text) is None, text
    assert scoured.apply("The ridge was stripped to rock by the wind.") is not None


def test_no_wind_effect_rule_positive_negative_and_weather_only():
    rule = rl.RULES["text.no_wind_effect"]
    assert rule.apply("Saw no wind effect to treeline.").label == "none_seen"
    assert rule.apply("Snow was untouched by the wind in the trees.").label == "none_seen"
    assert rule.apply("Lots of wind effect up high.") is None
    # "no wind" today is weather, not an observed wind effect
    assert rule.apply("No wind today, overcast and cold.") is None


def test_negation_is_per_clause():
    rule = rl.RULES["text.wind_affected"]
    text = "In the trees we saw no wind affect, but higher up wind affected snow appeared."
    hit = rule.apply(text)
    assert hit is not None and "higher up wind affected snow" in hit.quote


@pytest.mark.parametrize(
    ("rule_id", "pos", "neg"),
    [
        ("field.wind_affected", {"quick.snowConditions": ["powder", "windAffected"]}, {"quick.snowConditions": ["powder"]}),
        ("field.lee_start_zone", {"avalanche.windExposure": "crossLoadedSlope"}, {"avalanche.windExposure": "downFlow"}),
        ("field.no_wind_exposure", {"avalanche.windExposure": "noWindExposure"}, {}),
    ],
)
def test_field_rules(rule_id, pos, neg):
    rule = rl.RULES[rule_id]
    assert rule.apply(pos).label == rule.label
    assert rule.apply(neg) is None
    # A field rule reads a ticked box, which has no negation; the negated case is the box not ticked.
    assert rule.apply({"quick.snowConditions": []}) is None


def test_quote_is_short_and_from_the_matching_sentence():
    long = "First sentence about the approach. " + ("Lots of filler words here " * 20) + "then a wind slab cracked. Last one."
    hit = rl.RULES["text.wind_slab"].apply(long)
    assert len(hit.quote) <= 200 and "wind slab" in hit.quote and "approach" not in hit.quote


# ------------------------------------------------------------ database helpers


@pytest.fixture
def real(conn):
    load_all(conn, DEFAULT_MANIFEST)
    return conn


def add_report(conn, tmp_path, sid, text, lat=SUMMIT[0], lon=SUMMIT[1], wind=None,
               observed="2026-01-10T07:00:00Z", region="lake_louise"):
    raw = tmp_path / f"submission_{sid}.json"
    raw.write_text(json.dumps({"submissionID": sid, "observations": {"quick": {"comment": text}}}), encoding="utf-8")
    conn.execute(
        """INSERT INTO min_submissions (submission_id, observed_utc, published_utc, lat, lon, region_id, title, url, author,
               obs_types, wind_json, image_count, raw_path, fetched_utc, method_version)
           VALUES (?, ?, '2026-01-11T03:00:00Z', ?, ?, ?, ?, ?, 'someone', 'quick', ?, 0, ?, '2026-12-18T00:00:00Z', 't')""",
        (sid, observed, lat, lon, region, f"Report {sid}", f"https://avalanche.ca/mountain-information-network/submissions/{sid}",
         json.dumps(wind or {}), str(raw)),
    )
    conn.commit()


def cands(conn, sid=None):
    q = "SELECT * FROM label_candidates" + (" WHERE submission_id = ?" if sid else "") + " ORDER BY candidate_id"
    return [dict(r) for r in conn.execute(q, (sid,) if sid else ())]


# ------------------------------------------------------------ matching


def test_match_within_2_km_else_region(real):
    m = mt.nearest(real, *SUMMIT)
    assert m.kind in ("peak", "route") and m.distance_m < 50 and m.peak_id == "victoria_north"
    far = mt.nearest(real, SUMMIT[0] + 0.05, SUMMIT[1])  # about 5.6 km north
    assert far == mt.Match("region", None, None, None, None)


# ------------------------------------------------------------ propose and review


def test_propose_makes_one_candidate_per_rule_and_rerun_adds_none(real, tmp_path):
    add_report(real, tmp_path, "a", "Wind slab on the east side. More wind slabs lower down. Ridge scoured.",
               wind={"quick.snowConditions": ["windAffected"]})
    add_report(real, tmp_path, "b", "Calm, deep powder, lovely day.")
    r1 = lc.propose(real, NOW)
    assert r1.new == 3 and r1.reports == 2
    assert sorted(c["rule_id"] for c in cands(real)) == ["field.wind_affected", "text.scoured", "text.wind_slab"]
    r2 = lc.propose(real, NOW)
    assert r2.new == 0 and r2.refreshed == 3 and len(cands(real)) == 3


def test_rerun_does_not_reset_reviewed_candidates(real, tmp_path):
    add_report(real, tmp_path, "a", "Wind slab on the east side.")
    lc.propose(real, NOW)
    (c,) = cands(real)
    lc.review(real, c["candidate_id"], "rejected", note="old buried slab, not new loading", now=NOW)
    r = lc.propose(real, NOW)
    assert r.kept_reviewed == 1
    (after,) = cands(real)
    assert after["review_status"] == "rejected" and after["note"].startswith("old buried slab")


def test_report_without_raw_file_still_gets_field_rules(real, tmp_path):
    add_report(real, tmp_path, "a", "Wind slab.", wind={"avalanche.windExposure": "leeSlope"})
    (tmp_path / "submission_a.json").unlink()
    r = lc.propose(real, NOW)
    assert r.without_text == 1 and [c["rule_id"] for c in cands(real)] == ["field.lee_start_zone"]
    assert cands(real)[0]["evidence_quote"] == "ticked: avalanche.windExposure=leeSlope"


def test_review_validates_input(real, tmp_path):
    add_report(real, tmp_path, "a", "Wind slab.")
    lc.propose(real, NOW)
    cid = cands(real)[0]["candidate_id"]
    with pytest.raises(ValueError):
        lc.review(real, cid, "maybe")
    with pytest.raises(ValueError):
        lc.review(real, cid, "accepted", "very loaded")
    with pytest.raises(KeyError):
        lc.review(real, 999, "accepted")


def test_next_todo_prefers_matched_and_near(real, tmp_path):
    add_report(real, tmp_path, "far", "Wind slab.", lat=SUMMIT[0] + 0.05)
    add_report(real, tmp_path, "near", "Wind slab.")
    lc.propose(real, NOW)
    assert lc.next_todo(real)["submission_id"] == "near"


# ------------------------------------------------------------ promote


@pytest.mark.parametrize(
    ("labels", "expected"),
    [({"loaded"}, "loaded"), ({"loaded", "scoured"}, "mixed"), ({"loaded", "mixed"}, "mixed"),
     ({"none_seen"}, "none_seen"), ({"none_seen", "loaded"}, None), ({"unknown"}, None), (set(), None)],
)
def test_combine(labels, expected):
    assert pr.combine(labels) == expected


def test_promote_is_idempotent_and_links_back(real, tmp_path):
    add_report(real, tmp_path, "a", "Wind slab on the east side. Ridge scoured.")
    lc.propose(real, NOW)
    slab, scour = (c["candidate_id"] for c in cands(real))
    lc.review(real, slab, "accepted", now=NOW)
    lc.review(real, scour, "rejected", now=NOW)
    pr.promote(real)
    pr.promote(real)
    rows = [dict(r) for r in real.execute("SELECT * FROM observations")]
    assert len(rows) == 1
    o = rows[0]
    assert (o["obs_key"], o["source_type"], o["wind_effect"], o["confidence"]) == ("min-a", "min_report", "loaded", "medium")
    assert o["observed_at_utc"] == "2026-01-10T07:00:00Z" and o["time_precision"] == "day"  # local midnight
    assert o["peak_id"] == "victoria_north" and o["needs_review"] == 0
    ev = [dict(r) for r in real.execute("SELECT * FROM observation_evidence")]
    assert len(ev) == 1 and ev[0]["kind"] == "link" and ev[0]["url"].endswith("/a") and ev[0]["text"] is None
    by_id = {c["candidate_id"]: c for c in cands(real)}
    assert by_id[slab]["obs_key"] == "min-a" and by_id[scour]["obs_key"] is None
    assert "Wind slab on the east side" not in o["sentence"]  # the report's text is not copied


def test_changing_the_label_and_unaccepting_updates_the_observation(real, tmp_path):
    add_report(real, tmp_path, "a", "Wind slab on the east side.")
    lc.propose(real, NOW)
    (c,) = cands(real)
    lc.review(real, c["candidate_id"], "accepted", "mixed", now=NOW)
    pr.promote(real)
    assert real.execute("SELECT wind_effect FROM observations").fetchone()[0] == "mixed"
    lc.review(real, c["candidate_id"], "rejected", now=NOW)
    r = pr.promote(real)
    assert r.removed == 1 and real.execute("SELECT COUNT(*) FROM observations").fetchone()[0] == 0
    assert cands(real)[0]["obs_key"] is None


def test_conflict_is_not_promoted(real, tmp_path):
    add_report(real, tmp_path, "a", "No wind effect in the trees. Wind slab at the col.")
    lc.propose(real, NOW)
    for c in cands(real):
        lc.review(real, c["candidate_id"], "accepted", now=NOW)
    r = pr.promote(real)
    assert r.conflicts == ["a"] and r.promoted == 0


# ------------------------------------------------------------ CLI


def test_cli_propose_stats_promote(tmp_path, capsys):
    from mountain_software import db

    db_path = tmp_path / "m.sqlite"
    conn = db.connect(db_path)
    load_all(conn, DEFAULT_MANIFEST)
    add_report(conn, tmp_path, "a", "Wind slab on the east side.")
    assert cli.main(["--db", str(db_path), "labels", "propose"]) == 0
    assert "1 new" in capsys.readouterr().out
    cid = cands(conn)[0]["candidate_id"]
    lc.review(conn, cid, "accepted", now=NOW)
    assert cli.main(["--db", str(db_path), "labels", "promote"]) == 0
    assert "1 observations from accepted candidates" in capsys.readouterr().out
    assert cli.main(["--db", str(db_path), "labels", "stats"]) == 0
    out = capsys.readouterr().out
    assert "by status:  todo 0, accepted 1, rejected 0" in out
    assert "accepted  loaded        1" in out
    assert "promoted to observations: 1" in out


def test_migration_13_checks_quote_length_and_status(real, tmp_path):
    import sqlite3

    add_report(real, tmp_path, "a", "x")
    with pytest.raises(sqlite3.IntegrityError):
        real.execute("""INSERT INTO label_candidates (submission_id, rule_id, rule_version, proposed_wind_effect,
                        evidence_quote, match_kind, proposed_utc) VALUES ('a', 'r', '1', 'loaded', ?, 'region', 'now')""",
                     ("x" * 201,))
    with pytest.raises(sqlite3.IntegrityError):
        real.execute("""INSERT INTO label_candidates (submission_id, rule_id, rule_version, proposed_wind_effect,
                        evidence_quote, match_kind, review_status, proposed_utc)
                        VALUES ('a', 'r', '1', 'loaded', 'q', 'region', 'maybe', 'now')""")
