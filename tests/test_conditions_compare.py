"""P4-04: every peak side by side, sorted by region and peak, missing data marked. Made-up data."""

from datetime import timedelta

import pytest

from mountain_software import cli
from mountain_software.conditions import compare as cc
from test_conditions_summary import AS_OF, add_run, conn  # noqa: F401  (pytest fixture)


def test_every_peak_appears_even_without_data(conn):  # noqa: F811
    rows = cc.compare(conn, AS_OF)
    assert [(r.region_id, r.peak_id) for r in rows] == [("r", "grid_peak"), ("r", "route_peak")]
    for r in rows:
        assert r.snowfall_72h_cm is None and r.transport_hours is None
        assert set(r.missing) == {"weather", "data age", "official forecast", "exposure results"}
    text = cc.render(rows, "2026-11-09T18:00:00Z")
    assert text.count("missing") >= 8


def test_rows_carry_values_and_age(conn):  # noqa: F811
    add_run(conn, 1, AS_OF - timedelta(hours=6), wind=40.0, snow=0.5)
    rows = {r.peak_id: r for r in cc.compare(conn, AS_OF)}
    g = rows["grid_peak"]
    assert (g.snowfall_72h_cm, g.transport_hours, g.wind_hours, g.data_age_hours) == (36.0, 72, 72, 6.0)
    assert g.missing == ["official forecast", "exposure results"]
    assert rows["route_peak"].missing == ["weather", "data age", "official forecast", "exposure results"]


def test_order_is_region_then_peak_never_by_values(conn):  # noqa: F811
    conn.execute("INSERT INTO regions (region_id, name) VALUES ('a', 'A first')")
    conn.execute("INSERT INTO peaks (peak_id, name, region_id) VALUES ('zz_peak', 'Z', 'a')")
    add_run(conn, 1, AS_OF - timedelta(hours=6), wind=80.0, snow=3.0)  # grid_peak has the most snow and wind
    ids = [(r.region_id, r.peak_id) for r in cc.compare(conn, AS_OF)]
    assert ids == [("a", "zz_peak"), ("r", "grid_peak"), ("r", "route_peak")]


def test_cli_table_and_json(conn, tmp_path, capsys):  # noqa: F811
    db_path = str(tmp_path / "m.sqlite")
    assert cli.main(["--db", db_path, "conditions", "compare", "--as-of", "2026-11-09T18:00Z"]) == 0
    out = capsys.readouterr().out
    assert "sorted by region and peak, not ranked" in out and "grid_peak" in out and "route_peak" in out
    assert cli.main(["--db", db_path, "conditions", "compare", "--as-of", "2026-11-09T18:00Z", "--json"]) == 0
    assert '"peak_id": "route_peak"' in capsys.readouterr().out


def test_as_of_without_zone_is_refused(conn, tmp_path):  # noqa: F811
    with pytest.raises(SystemExit):
        cli.main(["--db", str(tmp_path / "m.sqlite"), "conditions", "compare", "--as-of", "2026-11-09T18:00"])
