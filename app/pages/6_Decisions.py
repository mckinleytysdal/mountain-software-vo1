"""Decisions page (P5-01)."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import AVCAN, LABEL, RAMP, ROOT, footer, setup_page  # noqa: E402

from mountain_software.exposure import index as ex  # noqa: E402
from mountain_software.viewer import data as vd  # noqa: E402

conn, db_path = setup_page("Decisions")

def page_decisions(conn) -> None:
    st.header("Every decision, with the reason")
    q = st.text_input("Search", key="dec_q")
    for d in vd.decisions():
        if q and q.lower() not in (d["id"] + d["title"] + d["text"]).lower():
            continue
        with st.expander(f"{d['id']} · {d['title']}"):
            st.caption(d["section"])
            st.markdown(d["text"])


page_decisions(conn)


footer()
