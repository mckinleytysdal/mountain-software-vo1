"""Research page (P5-01)."""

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

conn, db_path = setup_page("Research")

def page_findings(conn) -> None:
    st.header("What I think and why")
    st.write("Each result below is recomputed from the database. Exploratory, with the uncertainty stated.")
    stats = vd.station_summary(conn)
    if stats:
        st.subheader("Model wind vs Bosworth Upper ridge-top station")
        st.caption(stats[0]["cell_note"])
        df = pd.DataFrame([{k: s[k] for k in ("variable", "model_variable", "n", "bias", "mae", "corr", "station_mean", "model_mean")} for s in stats])
        st.dataframe(df.round(2), hide_index=True)
        st.write("Reading: 10 m model wind far below measured ridge wind means the index must use ridge-height (700 hPa) wind, mixed by height.")
    else:
        st.info("No station data in this database yet. See docs/stations.md for the recorded result.")
    scans = vd.scan_series(ROOT / "data/processed/reports")
    if scans:
        st.subheader("Potential loading per day (72 h windows)")
        rows = [{"day": r["day"], "wind": k, "loading": r["loading"]} for k, v in scans.items() for r in v]
        chart = alt.Chart(pd.DataFrame(rows)).mark_line().encode(x="day:T", y="loading:Q", color="wind:N")
        st.altair_chart(chart, width="stretch")
    st.subheader("Documents")
    for doc in ("docs/research-log/2026-11-18-terrain-exposure-observations.md", "docs/stations.md", "docs/literature.md"):
        with st.expander(doc):
            st.markdown((ROOT / doc).read_text(encoding="utf-8"))


def evaluation_notes() -> None:
    st.subheader("B0 vs M1 against reviewed labels")
    notes = [p for p in vd.research_notes() if p.name.endswith("-b0-vs-m1.md")]
    if not notes:
        st.info("No evaluation note yet. Run `uv run mountain evaluate` (or Data health > Evaluate B0 vs M1).")
    else:
        st.markdown(notes[0].read_text(encoding="utf-8"))
    st.subheader("Research log")
    for p in vd.research_notes():
        with st.expander(p.name):
            st.markdown(p.read_text(encoding="utf-8"))


page_findings(conn)
evaluation_notes()


footer()
