"""Data health page (P5-01)."""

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

conn, db_path = setup_page("Data health")

from common import run_cmd  # noqa: E402

def coverage_tables(conn) -> None:
    from mountain_software.health.coverage import coverage
    from mountain_software.health.sources import sources_summary
    from mountain_software.validation.stations import freshness

    now = datetime.now(UTC)
    st.header("Data health")
    st.caption(f"As of {now:%Y-%m-%d %H:%M} UTC. Stale after 36 h since a model run was issued.")
    rows = [r.as_dict() for r in coverage(conn, now)]
    from mountain_software.service.jobs import health, job_states

    fresh = health(conn, now)
    quiet = [h for h in fresh if h.quiet]
    st.subheader("Is each source still bringing new data?")
    if quiet:
        st.warning("Gone quiet: " + "; ".join(f"{h.title} ({h.why})" for h in quiet))
    st.dataframe(pd.DataFrame([{"source": h.title, "newest (UTC)": h.newest_utc, "age (h)": h.age_h and round(h.age_h, 1),
                                "state": h.why} for h in fresh]), hide_index=True)
    jobs = job_states(conn)
    if jobs:
        st.subheader("Always-on service: jobs")
        st.dataframe(pd.DataFrame(jobs), hide_index=True)
    st.subheader("Coverage per route and summit grid")
    st.dataframe(pd.DataFrame(rows) if rows else pd.DataFrame([{"note": "nothing loaded yet"}]), hide_index=True)
    st.subheader("Sources (last run)")
    st.dataframe(pd.DataFrame(sources_summary(conn)), hide_index=True)
    st.subheader("Ridge-top stations (newest measurement)")
    st.dataframe(pd.DataFrame(freshness(conn, now)), hide_index=True)
    from mountain_software.catalogue.elevenk import unplaced

    missing = unplaced()
    if missing:
        st.subheader(f"Listed 11,000ers not loaded yet ({len(missing)})")
        st.caption("No summit point yet: no official name point, or one point shared by a whole massif (D77).")
        st.dataframe(pd.DataFrame(missing), hide_index=True)


STEPS = [
    ("Load routes", ["routes", "load"]),
    ("Weather cells", ["weather", "cells"]),
    ("Backfill weather (manifest plan)", ["weather", "backfill"]),
    ("Collect newest model run", ["weather", "collect"]),
    ("Terrain features", ["terrain", "compute"]),
    ("Avalanche Canada forecasts", ["avcan", "forecasts"]),
    ("MIN reports, last 14 days", ["avcan", "min", "--since", (datetime.now(UTC) - timedelta(days=14)).date().isoformat()]),
    ("Ridge-top stations", ["stations", "collect"]),
    ("Propose label candidates", ["labels", "propose"]),
    ("Evaluate B0 vs M1", ["evaluate"]),
    ("Score every route and summit grid (now)", ["exposure", "all"]),
    ("Daily round: collect everything, then score", ["daily"]),
    ("Daily round (dry run: list steps only)", ["daily", "--dry-run"]),
    ("Run tests", None),
]


def page_run(db_path: str) -> None:
    st.header("Run pipeline")
    st.write("Each button runs one step and shows its output. Every step is idempotent: rerunning it adds no duplicate rows.")
    for label, cmd in STEPS:
        if st.button(label, key=f"run_{label}"):
            args = [sys.executable, "-m", "pytest", "-q"] if cmd is None else [sys.executable, "-m", "mountain_software.cli", "--db", db_path, *cmd]
            with st.spinner(f"Running {label}…"):
                code, out = run_cmd(args)
            (st.success if code == 0 else st.error)(f"{label}: exit code {code}")
            st.code(out or "(no output)")
    st.caption("The weather API's free tier has a daily limit; if it is reached, the step says so and a rerun later continues where it stopped.")


coverage_tables(conn)
page_run(db_path)


footer()
