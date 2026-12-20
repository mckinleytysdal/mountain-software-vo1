"""P6-07a: summit-height values from four models on pressure levels. Offline; synthetic responses."""

from datetime import UTC, datetime

import pytest

from mountain_software import cli
from mountain_software.weather import multimodel as mm
from mountain_software.weather.multimodel import Level

NOW = datetime(2026, 12, 19, 0, tzinfo=UTC)

# One sounding: 850 hPa 1,450 m +2 C, 700 hPa 2,850 m -8 C, 600 hPa 4,000 m -18 C, 500 hPa 5,500 m -30 C
PROFILE = {850: (1450.0, 2.0, 20.0, 250.0), 700: (2850.0, -8.0, 40.0, 260.0),
           600: (4000.0, -18.0, 60.0, 280.0), 500: (5500.0, -30.0, 90.0, 290.0)}


def levels(profile=PROFILE):
    return [Level(hpa, h, t, w, d) for hpa, (h, t, w, d) in profile.items()]


def test_temperature_and_wind_are_interpolated_in_height():
    t, w, d = mm.at_height(levels(), 3425.0)  # halfway between 700 and 600 hPa
    assert t == pytest.approx(-13.0)
    assert 260 < d < 280 and 45 < w < 50  # vector mean is a little under the 50 km/h scalar mean
    assert mm.at_height(levels(), 6000.0) == (None, None, None)  # above the top level: not guessed


def test_wind_direction_averages_across_north():
    p = {700: (2800.0, -8.0, 40.0, 350.0), 600: (4000.0, -18.0, 40.0, 10.0)}
    _, w, d = mm.at_height(levels(p), 3400.0)
    assert d == pytest.approx(0.0, abs=0.5) or d == pytest.approx(360.0, abs=0.5)
    assert w == pytest.approx(40 * __import__("math").cos(__import__("math").radians(10)), rel=1e-3)


def test_freezing_level_from_the_profile():
    fz, note = mm.freezing_level(levels())
    assert fz == pytest.approx(1450 + 0.2 * 1400) and note == "from levels"  # +2 to -8 over 1,400 m
    cold = {k: (h, t - 10, w, d) for k, (h, t, w, d) in PROFILE.items()}
    assert mm.freezing_level(levels(cold))[0] is None and "below" in mm.freezing_level(levels(cold))[1]
    warm = {k: (h, t + 40, w, d) for k, (h, t, w, d) in PROFILE.items()}
    assert mm.freezing_level(levels(warm)) == (None, "above 5500 m")


def fake_response(n_locations=1, hours=3):
    h = {"time": [f"2026-12-19T{i:02d}:00" for i in range(hours)]}
    for i, m in enumerate(mm.MODELS):
        for lvl, (hgt, t, w, d) in PROFILE.items():
            h[f"temperature_{lvl}hPa_{m}"] = [t + i * 0.5] * hours
            h[f"wind_speed_{lvl}hPa_{m}"] = [w + i * 5] * hours
            h[f"wind_direction_{lvl}hPa_{m}"] = [d] * hours
            h[f"geopotential_height_{lvl}hPa_{m}"] = [hgt] * hours
        h[f"snowfall_{m}"] = [0.2] * hours
        h[f"precipitation_{m}"] = [0.3] * hours
        h[f"freezing_level_height_{m}"] = [None if m in ("ecmwf_ifs025", "gem_seamless") else 1600.0] * hours
    loc = {"latitude": 51.35, "longitude": -116.2, "elevation": 3300.0, "hourly": h}
    return [dict(loc) for _ in range(n_locations)] if n_locations > 1 else loc


class FakeApi:
    def __init__(self):
        self.calls = []

    def __call__(self, url, params):
        n = len(params["latitude"].split(","))
        self.calls.append(params)
        return 200, fake_response(n)


@pytest.fixture
def peaks(conn):
    conn.execute("INSERT INTO regions (region_id, name) VALUES ('r', 'r')")
    rows = [(f"p{i:02d}", f"Peak {i}", 51 + i / 100, -116.0, 3425.0) for i in range(12)]
    conn.executemany("INSERT INTO peaks (peak_id, name, region_id, summit_lat, summit_lon, published_elev_m) "
                     "VALUES (?, ?, 'r', ?, ?, ?)", rows)
    return conn


def test_collect_batches_peaks_and_reads_back_a_table(peaks, tmp_path):
    api = FakeApi()
    rep = mm.collect(peaks, api, raw_dir=tmp_path, now=NOW)
    assert rep.errors == [] and rep.peaks == 12 and rep.requests == 2  # 10 + 2
    assert set(api.calls[0]["models"].split(",")) == set(mm.MODELS)
    assert "geopotential_height_600hPa" in api.calls[0]["hourly"]
    assert peaks.execute("SELECT COUNT(*) FROM mm_levels").fetchone()[0] == 12 * 4 * 3 * 4
    assert any((tmp_path / "openmeteo" / "multimodel").rglob("*.json"))  # raw kept
    hours, meta = mm.table(peaks, "p00", start=NOW, hours=3)
    assert len(hours) == 3 and meta["elev_m"] == 3425.0
    temps = [m.temperature_c for m in hours[0].models]
    assert temps == pytest.approx([-13.0, -12.5, -12.0, -11.5])
    lo, mid, hi = hours[0].spread("temperature_c")
    assert (lo, hi) == pytest.approx((-13.0, -11.5))
    assert all(m.freezing_level_m is not None for m in hours[0].models)  # derived for all four models
    text = mm.format_table(hours, meta, every=1)
    assert "ECMWF IFS" in text and "not slope conditions" in text


def test_a_lower_elevation_band_like_mid_mountain(peaks, tmp_path):
    mm.collect(peaks, FakeApi(), raw_dir=tmp_path, peak_ids=["p00"], now=NOW)
    hours, meta = mm.table(peaks, "p00", elev_m=2150.0, start=NOW, hours=1)
    assert meta["elev_m"] == 2150.0
    assert hours[0].models[0].temperature_c == pytest.approx(-3.0)  # halfway 850 to 700 hPa


def test_cli_prints_the_table(peaks, tmp_path, capsys, monkeypatch):
    db_path = tmp_path / "d.sqlite"
    from mountain_software import db
    disk = db.connect(db_path)
    peaks.commit()
    peaks.backup(disk)
    disk.close()
    monkeypatch.setattr(mm, "http_fetcher", lambda: FakeApi())
    assert cli.main(["--db", str(db_path), "weather", "summit-models", "--raw-dir", str(tmp_path / "raw")]) == 0
    assert "12 peaks" in capsys.readouterr().out
    assert cli.main(["--db", str(db_path), "weather", "summit", "--peak", "p00", "--start", "2026-12-19T00:00Z"]) == 0
    assert "Peak 0 at 3425 m" in capsys.readouterr().out


def test_meteogram_rows_add_up_snow_per_model_and_profile_reads_levels(peaks, tmp_path):
    mm.collect(peaks, FakeApi(), raw_dir=tmp_path, peak_ids=["p00"], now=NOW)
    hours, _ = mm.table(peaks, "p00", start=NOW, hours=3)
    rows = mm.meteogram_rows(hours)
    assert len(rows) == 3 * 4
    gfs = [r for r in rows if r["model"] == "GFS"]
    assert [r["snowfall_total_cm"] for r in gfs] == pytest.approx([0.2, 0.4, 0.6])
    assert {r["wind_from"] for r in gfs} == {"W"}  # 260 to 280 degrees at 3,425 m
    prof = mm.profile(peaks, "p00", "2026-12-19T01:00:00Z")
    assert len(prof) == 4 * 4  # four models, four levels
    ecmwf = [r for r in prof if r["model"] == "ECMWF IFS"]
    assert [r["height_m"] for r in ecmwf] == [1450.0, 2850.0, 4000.0, 5500.0]
    assert ecmwf[0]["temperature_c"] == 2.0
    assert mm.profile(peaks, "p11", "2026-12-19T01:00:00Z") == []  # nothing fetched for that peak


def test_freezing_gaps_sentence_counts_instead_of_listing():
    rows = [{"freezing_level_m": 1600.0, "freezing_note": "from levels"},
            {"freezing_level_m": None, "freezing_note": "below 1303 m (850 hPa already below 0 C)"},
            {"freezing_level_m": None, "freezing_note": "below 1450 m (850 hPa already below 0 C)"},
            {"freezing_level_m": None, "freezing_note": "above 5500 m"}]
    s = mm.freezing_gaps(rows)
    assert s.startswith("Freezing level known for 1 of 4 model-hours")
    assert "In 2 it is below the lowest level the model gives (1303 to 1450 m)" in s and "In 1 it is above" in s
