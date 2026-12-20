"""Search page (P6-04): every peak, web report, MIN report and observation the database holds."""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import footer, setup_page  # noqa: E402

from mountain_software import search as sr  # noqa: E402

conn, db_path = setup_page("Search")

KIND_LABEL = {"peak": "Peak", "web_report": "Web report", "min_report": "MIN report", "observation": "Observation",
              "capture": "Captured post"}
PLURAL = {"peak": "peaks", "web_report": "web reports", "min_report": "MIN reports", "observation": "observations",
          "capture": "captured posts"}


def page_search(conn) -> None:
    st.header("Search the mountain network")
    n = sr.counts(conn)
    st.caption("Searches titles, places, authors and the short quotes behind each fact: "
               + ", ".join(f"{n.get(k, 0)} {PLURAL[k]}" for k in sr.KINDS)
               + ". Report text is never stored, so it is not searched; follow the link to read a report.")
    q = st.text_input("Words (all must appear; word* matches a start)", key="search_q",
                      placeholder="wind slab temple")
    c1, c2, c3 = st.columns(3)
    kind = c1.selectbox("Kind", ["any", *sr.KINDS], format_func=lambda k: KIND_LABEL.get(k, "Any"), key="search_kind")
    peaks = ["any", *sr.peak_ids(conn)]
    peak = c2.selectbox("Peak", peaks, key="search_peak")
    since = c3.text_input("Dated on or after (YYYY-MM-DD)", key="search_since")
    if not q.strip():
        return
    hits = sr.search(conn, q, kind=None if kind == "any" else kind, peak_id=None if peak == "any" else peak,
                     since=since.strip() or None, limit=100)
    st.write(f"{len(hits)} results")
    for h in hits:
        head = f"**{h.title}** · {KIND_LABEL[h.kind]}"
        if h.day:
            head += f" · {h.day}"
        if h.peak_id:
            head += f" · peak `{h.peak_id}`"
        st.markdown(head)
        if h.snippet:
            st.caption(h.snippet)
        if h.url:
            st.markdown(f"[{h.url}]({h.url})")


page_search(conn)

footer()
