"""Overview page (P5-01)."""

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

conn, db_path = setup_page("Overview")

def page_status(conn) -> None:
    st.header("Where we are")
    checks = vd.status_checks(conn)
    icon = {"done": "✅", "partial": "🔄", "blocked": "⏸"}
    for c in checks:
        st.markdown(f"{icon[c['state']]} **{c['item']}** · {c['detail']}")
    st.subheader("Weather stored")
    wx = vd.weather_summary(conn)
    st.dataframe(pd.DataFrame(wx) if wx else pd.DataFrame([{"note": "no weather yet: run Weather cells and Backfill"}]), hide_index=True)
    obs = vd.observations_summary(conn)
    st.metric("Labelled observations (loaded / scoured / none seen)", obs["labelled"], help="The research test needs about 10 to start.")


def compare_table(conn) -> None:
    from mountain_software.conditions.compare import compare

    st.subheader("Every peak side by side")
    st.caption("Sorted by region and peak, never ranked. Compare rows only when their data ages are similar.")
    start, why = ex.default_as_of(conn)
    st.caption(f"Opened at {why}.")
    c1, c2 = st.columns(2)
    day = c1.date_input("As of (UTC date)", value=start.date(), key="cmp_day")
    hour = c2.number_input("UTC hour", 0, 23, start.hour, key="cmp_hour")
    as_of = datetime(day.year, day.month, day.day, int(hour), tzinfo=UTC)
    rows = [r.as_dict() for r in compare(conn, as_of)]
    df = pd.DataFrame(rows)
    if not df.empty:
        df["missing"] = df["missing"].map(lambda m: ", ".join(m) or "-")
        df = df.drop(columns=["official_url"])
    st.dataframe(df, hide_index=True)


if vd.is_empty(conn):
    from common import empty_guidance

    st.header("Overview")
    empty_guidance()
else:
    page_status(conn)
    compare_table(conn)


footer()
