"""Mountain Software: local app, home page (P5-01).

Run from the repository folder:

    uv sync --group app
    uv run streamlit run app/Home.py

Pages (left sidebar): Overview, Peak, Input, Research, Data health, Decisions, Search, Topo map.
Every number comes from your own database or the docs in this repository.
"""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import AVCAN, LABEL, empty_guidance, footer, setup_page  # noqa: E402

from mountain_software.viewer import data as vd  # noqa: E402

conn, db_path = setup_page("Home")
st.title("Mountain Software")
st.write(
    "A research project: does weather history plus terrain from a DEM explain where wind loads and scours snow on "
    f"Canadian Rockies peaks better than a simple aspect rule? Everything here is {LABEL}: evidence to read next to "
    f"the official forecast ({AVCAN}), never a verdict."
)
if vd.is_empty(conn):
    empty_guidance()
else:
    st.dataframe(vd.peaks_table(conn), hide_index=True)
st.markdown(
    "- **Overview**: where the project stands, and every peak side by side for one time.\n"
    "- **Peak**: one peak's conditions brief, weather chart, exposure points and the official forecast link.\n"
    "- **Input**: add a field observation, a trip-report link or a route; review label candidates.\n"
    "- **Research**: results so far, with their uncertainty, and the research log.\n"
    "- **Data health**: what is stored, how fresh it is, and buttons that run each pipeline step.\n"
    "- **Decisions**: every design decision and its reason.\n"
    "- **Search**: every peak, web report, MIN report and observation, by title, place and quote.\n"
    "- **Topo map**: a peak in 3D with every 30 m of ground scored, for the last 72 h, the forecast, or any wind direction."
)
footer()
