"""Topo map page (P6-08): B0 and M1 on every terrain cell around a peak, in 3D."""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import empty_guidance, footer, setup_page  # noqa: E402

from mountain_software.exposure import index as ex  # noqa: E402
from mountain_software.viewer import data as vd  # noqa: E402
from mountain_software.viewer import topo_map as tm  # noqa: E402

conn, db_path = setup_page("Topo map")


@st.cache_data(max_entries=8, ttl=900, show_spinner="Scoring every terrain cell")
def page_html(db: str, peak: str, as_of: datetime) -> str:
    return tm.render(tm.build(conn, peak, as_of))


def topo_page() -> None:
    st.header("Topo map")
    peaks = vd.peak_ids(conn)
    if not peaks:
        empty_guidance()
        return
    want = st.query_params.get("peak", "athabasca")
    fresh, why = ex.default_as_of(conn)
    c1, c2, c3 = st.columns(3)
    peak = c1.selectbox("Peak", peaks, index=peaks.index(want) if want in peaks else 0, key="tm_peak")
    day = c2.date_input("As of (UTC date)", value=fresh.date(), key="tm_day")
    hour = c3.number_input("UTC hour", 0, 23, fresh.hour, key="tm_hour")
    as_of = datetime(day.year, day.month, day.day, int(hour), tzinfo=UTC)
    st.caption(f"Opened at {why}. Forecast hours use only model runs published by the chosen time. "
               "Past hours without such a run use archive values, and the map says when it does.")
    try:
        html = page_html(db_path, peak, as_of)
    except ValueError as exc:
        st.warning(f"Cannot draw this map yet: {exc}")
        return
    st.iframe(html, height=960)
    st.download_button("Download this map as one HTML file", html, file_name=f"{peak}-topo-{as_of:%Y%m%dT%H}Z.html", mime="text/html")


topo_page()
footer()
