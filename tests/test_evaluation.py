"""P4-03: B0 vs M1 scoring harness. Synthetic route, fake weather, made-up labels. No network."""

from datetime import UTC, date, datetime, timedelta

import numpy as np
import pytest

from mountain_software import cli
from mountain_software.evaluation import dataset as ds
from mountain_software.evaluation import report as er
from mountain_software.evaluation import score as sc
from mountain_software.evaluation import splits as sp
from mountain_software.exposure.index import ExposureParams
from mountain_software.observations.schema import parse_observation
from mountain_software.observations.store import store_observations
from test_exposure_pipeline import ready  # noqa: F401  (pytest fixture)
from test_terrain_pipeline import setup  # noqa: F401  (pytest fixture)


LOW = ExposureParams(transport_threshold_kmh=1.0)  # the fake weather is light: let M1 rank something


def row(key, day, group="lake_louise", label=1, m1=0.5, b0=0.5, hour=18):
    t = datetime(day.year, day.month, day.day, hour, tzinfo=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return ds.Row(key, t, t, group, group, "r", 1, label, m1, b0, m1, "own_field")


# ------------------------------------------------------------ splits


def test_region_holdout_never_separates_sir_douglas_and_fhr():
    # Both lie in the burstall region; the holdout unit is the region.
    assert ds.group_for("burstall") == "burstall"
    rows = [row("sd", date(2026, 1, 5), "burstall"), row("fhr", date(2026, 2, 5), "burstall"),
            row("ll", date(2026, 1, 9), "lake_louise"), row("ice", date(2026, 1, 9), "icefield")]
    for split in sp.leave_one_group_out(rows):
        sides = {r.obs_key: ("test" if r in split.test else "train") for r in rows}
        assert sides["sd"] == sides["fhr"], split.name


def test_chronological_keeps_whole_days_and_embargoes():
    rows = [row(f"d{i}-{k}", date(2026, 1, 1) + timedelta(days=i), "burstall", hour=10 + k)
            for i in range(20) for k in range(2)]
    s = sp.chronological(rows)
    train_days = {sp.local_day(r) for r in s.train}
    test_days = {sp.local_day(r) for r in s.test}
    assert train_days.isdisjoint(test_days)
    assert min(test_days) - max(train_days) > timedelta(days=sp.EMBARGO_DAYS)
    assert s.dropped == 2 * sp.EMBARGO_DAYS
    assert len(s.train) + len(s.test) + s.dropped == len(rows)
    # The same local day for Sir Douglas and FHR is never split.
    pair = [row("sd", date(2026, 1, 20), "burstall", hour=17), row("fhr", date(2026, 1, 20), "burstall", hour=23)]
    s2 = sp.chronological(rows + pair)
    assert (pair[0] in s2.test) == (pair[1] in s2.test)


def test_chronological_with_one_day_scores_nothing():
    s = sp.chronological([row("a", date(2026, 1, 1)), row("b", date(2026, 1, 1))])
    assert s.train == [] and s.test == [] and s.dropped == 2


# ------------------------------------------------------------ scores


def test_auc_and_balanced_accuracy_known_values():
    assert sc.roc_auc([1, 1, 0, 0], [0.9, 0.8, 0.2, 0.1]) == 1.0
    assert sc.roc_auc([1, 1, 0, 0], [0.1, 0.2, 0.8, 0.9]) == 0.0
    assert sc.roc_auc([1, 0], [0.5, 0.5]) == 0.5
    assert sc.roc_auc([1, 1], [0.1, 0.2]) is None
    assert sc.balanced_accuracy([1, 1, 0, 0], [1, 0, 0, 0]) == 0.75
    assert sc.choose_cutoff([1, 1, 0, 0], [0.9, 0.7, 0.4, 0.1]) == 0.7


def test_bootstrap_is_reproducible_and_paired():
    rng = np.random.default_rng(1)
    y = rng.integers(0, 2, 40)
    b0, m1 = rng.random(40), y * 0.5 + rng.random(40) * 0.6
    a = sc.bootstrap_auc(y, b0, m1)
    b = sc.bootstrap_auc(y, b0, m1)
    assert a["m1"].low == b["m1"].low and a["m1_minus_b0"].high == b["m1_minus_b0"].high
    assert a["resamples_used"] + a["resamples_skipped"] == sc.N_BOOT
    assert a["m1"].low <= a["m1"].value <= a["m1"].high
    assert sc.bootstrap_auc(y, b0, m1, seed=2)["m1"].low != a["m1"].low


# ------------------------------------------------------------ dataset on a real pipeline (synthetic data)


def add_obs(conn, key, when, effect, lat=51.4027, lon=-116.30, review=False):
    o = parse_observation({"obs_key": key, "source_type": "own_field", "observer": "t", "observed_at": when,
                           "time_precision": "hour", "confidence": "high", "sentence": "test", "lat": lat, "lon": lon,
                           "wind_effect": effect, "needs_review": review})
    store_observations(conn, [o])


def test_no_label_is_scored_with_data_after_it_was_seen(ready, monkeypatch):  # noqa: F811
    conn = ready
    seen = datetime(2026, 10, 16, 7, 40, tzinfo=UTC)
    add_obs(conn, "a", seen, "loaded")
    calls = []
    real = ds.ex.route_exposure

    def spy(conn_, route_id, as_of, params=None, allow_stitched=True):
        calls.append(as_of)
        return real(conn_, route_id, as_of, params, allow_stitched)

    monkeypatch.setattr(ds.ex, "route_exposure", spy)
    d = ds.build(conn, LOW)
    assert calls == [datetime(2026, 10, 16, 7, tzinfo=UTC)] and calls[0] <= seen
    (r,) = d.rows
    # The 2026-10-16 00Z run is published at 03Z: usable. A run issued after the observation never is.
    cell = conn.execute("SELECT cell_id FROM route_point_cells LIMIT 1").fetchone()[0]
    wx = ds.ex.best_available_weather(conn, cell, calls[0] - timedelta(hours=72), calls[0], calls[0])
    assert max(w.issue_time for w in wx if w.issue_time) <= calls[0] - timedelta(hours=3)
    before = (r.m1, r.b0)
    conn.execute("""UPDATE forecast_snapshots SET wind_speed_700hpa_kmh = 150, wind_direction_700hpa_deg = 90,
                    wind_speed_10m_kmh = 150, wind_direction_10m_deg = 90 WHERE issue_time_utc > ?""",
                 ("2026-10-16T04:00:00Z",))
    (again,) = ds.build(conn, LOW).rows
    assert (again.m1, again.b0) == before  # changing later runs changes nothing


def test_labels_are_sorted_into_scored_reported_and_unusable(ready):  # noqa: F811
    conn = ready
    t = datetime(2026, 10, 16, 12, tzinfo=UTC)
    add_obs(conn, "loaded", t, "loaded")
    add_obs(conn, "mixed", t, "mixed")
    add_obs(conn, "none", t, "none_seen")
    add_obs(conn, "far", t, "scoured", lat=51.50)  # about 11 km away
    add_obs(conn, "draft", t, "loaded", review=True)
    d = ds.build(conn, LOW)
    assert [r.obs_key for r in d.rows] == ["loaded"]
    assert d.label_counts == {"loaded": 1, "mixed": 1, "none_seen": 1, "scoured": 1}
    assert d.unusable == {"more than 300 m from any route point (or no location)": 1}
    assert d.draft_skipped == 1


def test_three_labels_report_not_enough(ready, tmp_path):  # noqa: F811
    conn = ready
    for i, eff in enumerate(("loaded", "scoured", "loaded")):
        add_obs(conn, f"o{i}", datetime(2026, 10, 16, 8 + i, tzinfo=UTC), eff, lat=51.4027 + i * 0.001)
    e = er.evaluate(conn, LOW, now=datetime(2026, 12, 18, tzinfo=UTC))
    assert e.status == "not enough labels (3)"
    path = er.write(e, tmp_path)
    text = path.read_text(encoding="utf-8")
    assert path.name == "2026-12-18-b0-vs-m1.md"
    assert "**not enough labels (3).**" in text and "Usable scored labels: 3 (loaded 2, scoured 1)" in text
    assert "not a hazard rating" in text


def test_scored_report_with_enough_labels(monkeypatch, tmp_path):
    rows = [row(f"k{i}", date(2026, 1, 1) + timedelta(days=i), ("lake_louise", "icefield", "burstall")[i % 3],
                label=i % 2, m1=(i % 2) * 0.6 + (i % 5) / 10, b0=(i % 3) / 3) for i in range(30)]
    fake = ds.Dataset(rows=rows)
    fake.label_counts.update({"loaded": 15, "scoured": 15, "mixed": 2})
    monkeypatch.setattr(ds, "build", lambda conn, params=None: fake)
    e = er.evaluate(None, now=datetime(2026, 12, 18, tzinfo=UTC))
    assert e.status == "scored" and e.all_labels["m1"].value > e.all_labels["b0"].value
    names = [s.name for s in e.splits]
    assert names[0].startswith("chronological") and names[1:] == ["hold out burstall", "hold out icefield",
                                                                   "hold out lake_louise"]
    text = er.render(e)
    assert "| all usable (30), no holdout |" in text and "Balanced accuracy on the test side" in text


def test_cli_evaluate_writes_report(tmp_path, capsys):
    out = tmp_path / "log"
    assert cli.main(["--db", str(tmp_path / "m.sqlite"), "evaluate", "--out-dir", str(out)]) == 0
    assert "not enough labels (0)" in capsys.readouterr().out
    assert len(list(out.glob("*-b0-vs-m1.md"))) == 1


@pytest.mark.parametrize("effect", ["loaded", "scoured"])
def test_scored_classes(effect):
    assert ds.SCORED[effect] in (0, 1)


def test_no_transport_means_unusable_not_scored(ready):  # noqa: F811
    add_obs(ready, "calm", datetime(2026, 10, 16, 12, tzinfo=UTC), "loaded")
    d = ds.build(ready)  # default 25 km/h threshold: the light fake wind moves no snow, M1 has nothing to rank
    assert d.rows == [] and d.unusable == {"no weather known before the observation, or M1 had no transport to rank": 1}
