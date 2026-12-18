"""The data-age caption on the Explore page (regression: archive-only weather read as 'No weather')."""

from mountain_software.viewer.data import window_caption


def test_no_weather():
    assert window_caption(None, 1.0, 0) == "No weather in this window."


def test_archive_only_weather_is_not_called_missing():
    text = window_caption(None, 1.0, 69)
    assert "No weather" not in text
    assert text.startswith("Data age unknown") and "69 h" in text and "stitched archive" in text


def test_known_age():
    assert window_caption(6.0, 0.25, 72) == "Data age at window end: 6 h · stitched-archive share 25%"
