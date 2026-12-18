"""Shared parts of the Mountain Software app (P5-01): database choice, page setup, footer.

Every page imports this. Pages read data only through functions in ``src/``
(``viewer.data``, ``conditions``, ``labels`` ...), never with SQL of their own.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from mountain_software import db  # noqa: E402
from mountain_software.viewer import data as vd  # noqa: E402

AVCAN = "https://avalanche.ca/forecasts"
LABEL = "relative exposure to potential wind loading"
# Colour ramp for the index: white to purple-blue, chosen so it does not look
# like the avalanche danger scale.
RAMP = ["#e4e9f2", "#3a3283"]
DEFAULT_DB = "data/processed/mountain.sqlite"  # relative paths are read from the repository folder


def resolve(path: str) -> Path:
    p = Path(path)
    return p if p.is_absolute() else ROOT / p


@st.cache_resource
def connect(path: str):
    return db.connect(resolve(path), check_same_thread=False)


def setup_page(title: str):
    """Page config, the sidebar database box, and the connection. Returns (conn, db_path).

    The chosen database lives in ``st.session_state["db"]`` (not a widget key), so it
    survives moving between pages.
    """
    st.set_page_config(page_title=f"{title} · Mountain Software", page_icon="⛰", layout="wide")
    st.session_state.setdefault("db", DEFAULT_DB)
    path = st.sidebar.text_input("Database", value=st.session_state["db"], key=f"_db_{title}")
    st.session_state["db"] = path
    if not resolve(path).exists():
        st.sidebar.warning("No database file yet: it is created empty. Start with Data health > Load routes.")
    return connect(path), path


def footer() -> None:
    st.divider()
    st.caption(
        f"Exploratory research output: {LABEL}, not a hazard rating, not an official warning, not a verified "
        f"observation. Official forecasts: {AVCAN}. Weather by Open-Meteo.com (CC BY 4.0), GEM HRDPS (ECCC). "
        "DEM: NRCan MRDEM-30 (OGL-Canada 2.0), contains modified Copernicus GLO-30 data. "
        "Field reports: Avalanche Canada Mountain Information Network (links only)."
    )


def empty_guidance() -> None:
    st.info(
        "This database is empty. To start: open **Data health** and press **Load routes**, then **Weather cells**, "
        "**Avalanche Canada forecasts** and **MIN reports**. Every step can be rerun without duplicates."
    )


def run_cmd(args: list[str]) -> tuple[int, str]:
    proc = subprocess.run(args, cwd=ROOT, capture_output=True, text=True)
    return proc.returncode, (proc.stdout + proc.stderr)[-6000:]


def _opt(where, label: str, options: tuple[str, ...], key: str) -> str | None:
    """A dropdown whose first choice is 'not recorded' (left out of the file)."""
    v = where.selectbox(label, ("not recorded", *options), key=key)
    return None if v == "not recorded" else v
