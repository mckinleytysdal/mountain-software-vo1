"""Input page (P5-01)."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import AVCAN, LABEL, RAMP, ROOT, _opt, footer, setup_page  # noqa: E402

from mountain_software.exposure import index as ex  # noqa: E402
from mountain_software.viewer import data as vd  # noqa: E402

conn, db_path = setup_page("Input")

def _report_link_form(conn) -> None:
    from mountain_software.observations import report_links as rl
    from mountain_software.observations import schema as sc

    st.subheader("Record a trip report as a link")
    st.write(
        "Keep the link, the author, the trip date and the facts you read, in your own words. "
        f"The report stays on its site: at most a {sc.QUOTE_MAX}-character quote is kept. Confidence starts at low."
    )
    folder = Path(st.session_state.get("report_folder", ROOT / "data/observations/reports"))
    peaks = vd.peak_ids(conn)
    if not peaks:
        st.info("Load routes first (Run pipeline > Load routes), so the peaks are known.")
        return
    with st.form("report_link"):
        url = st.text_input("Link to the report", key="l_url")
        c1, c2, c3 = st.columns(3)
        author = c1.text_input("Author (as published)", key="l_author")
        trip_date = c2.date_input("Trip date (when they were out)", key="l_trip")
        published = c3.date_input("Published (optional)", value=None, key="l_pub")
        c1, c2 = st.columns(2)
        peak = c1.selectbox("Peak", peaks, key="l_peak")
        confidence = c2.selectbox("Confidence", sc.CONFIDENCE, index=2, key="l_conf")
        summary = st.text_area("What the report says about wind and snow, in your words", key="l_summary")
        c1, c2, c3 = st.columns(3)
        wind_effect = c1.selectbox("Wind effect", sc.WIND_EFFECTS, index=len(sc.WIND_EFFECTS) - 1, key="l_effect")
        landform = c2.selectbox("Landform", sc.LANDFORMS, index=len(sc.LANDFORMS) - 1, key="l_landform")
        aspect = c3.number_input("Aspect degrees (optional)", value=None, min_value=0, max_value=360, key="l_aspect")
        signs = st.multiselect("Signs of wind transport mentioned", sc.TRANSPORT_SIGNS, key="l_signs")
        quote = st.text_input(f"Short quote (optional, at most {sc.QUOTE_MAX} characters)", key="l_quote")
        submitted = st.form_submit_button("Check and save the link")
    if not submitted:
        return
    try:
        path = rl.add_report_link(
            conn, folder, url=url, author=author, trip_date=trip_date, published=published, peak_id=peak,
            summary=summary, quote=quote, confidence=confidence,
            facts={"wind_effect": wind_effect, "landform": landform, "aspect_deg": aspect, "transport_signs": signs},
        )
    except sc.ObservationError as exc:
        st.error(f"Not saved: {exc}")
        return
    st.success(f"Saved and loaded: {path.name}")


def _capture_form(conn) -> None:
    from mountain_software import capture as cp

    st.subheader("Capture a post you are reading")
    st.write(
        "Paste the text of a post (a Facebook group, Instagram, a forum, an email) with its link and dates if you have "
        "them. The text is kept privately on this PC in `data/raw/captures/` and never committed or published; the "
        "database keeps the link, author as shown, dates and the wind facts the phrase rules find, each with a short quote."
    )
    folder = Path(st.session_state.get("capture_folder", ROOT / "data/raw/captures"))
    peaks = ["(none)", *vd.peak_ids(conn)]
    with st.form("capture"):
        text = st.text_area("Post text", height=180, key="c_text")
        c1, c2 = st.columns(2)
        url = c1.text_input("Link (optional)", key="c_url")
        platform = c2.selectbox("Where", cp.PLATFORMS, key="c_platform")
        c1, c2, c3 = st.columns(3)
        author = c1.text_input("Author as shown (optional)", key="c_author")
        posted = c2.date_input("Posted (optional)", value=None, key="c_posted")
        trip = c3.date_input("Trip date (optional)", value=None, key="c_trip")
        c1, c2 = st.columns(2)
        peak = c1.selectbox("Peak (optional)", peaks, key="c_peak")
        note = c2.text_input("Note (optional)", key="c_note")
        submitted = st.form_submit_button("Capture")
    if submitted:
        try:
            saved = cp.add(conn, text, url=url, platform=platform, author=author, posted=posted, observed=trip,
                           peak_id=None if peak == "(none)" else peak, note=note, raw_dir=folder)
        except cp.CaptureError as exc:
            st.error(f"Not saved: {exc}")
        else:
            st.success(f"Capture {saved.capture_id} {'saved' if saved.new else 'updated'}: "
                       f"{len(saved.facts)} wind facts found by the phrase rules.")
    rows = cp.recent(conn, 10)
    if rows:
        st.markdown("**Recent captures**")
        for c in rows:
            when = c["observed_date"] or c["posted_date"] or c["captured_utc"][:10]
            st.markdown(f"{when} · {c['platform']} · {c['author'] or 'author not given'}"
                        + (f" · [link]({c['url']})" if c["url"] else ""))
            for f in c["facts"]:
                st.caption(f"{f['label']} · {f['peak_id'] or 'no peak'}: \u201c{f['quote']}\u201d")


def _own_observation_form(conn) -> None:
    from mountain_software.observations import form as of
    from mountain_software.observations import schema as sc
    from mountain_software.observations.store import store_observations

    st.header("Add a field observation")
    st.write(
        "What you saw, where and when. Fill what you know and leave the rest. The form checks every field the same "
        "way `mountain obs load` does, writes one TOML file and loads it. Log negatives too (nothing seen)."
    )
    folder = Path(st.session_state.get("obs_folder", ROOT / "data/observations/own"))
    st.caption(f"Files go to `{folder}` (kept off GitHub). Observations are your own notes, not verified data.")
    peaks = vd.peak_ids(conn)
    routes = vd.route_ids(conn)
    with st.form("observation"):
        st.subheader("The main label")
        wind_effect = st.radio("Wind effect you saw", sc.WIND_EFFECTS, index=len(sc.WIND_EFFECTS) - 1,
                               horizontal=True, key="f_wind_effect",
                               help="loaded: new drifts, slabs, pillows. scoured: snow stripped, hard or rocky surface.")
        sentence = st.text_area("One or two plain sentences: what, where, how much", key="f_sentence")
        st.subheader("When and who")
        c1, c2, c3 = st.columns(3)
        day = c1.date_input("Date", key="f_day")
        clock = c2.time_input("Time", key="f_time", step=300)
        tz_name = c3.selectbox("Time zone", ("America/Edmonton", "America/Vancouver", "UTC"), key="f_tz",
                               help="America/Edmonton picks MST, MDT or Alberta Time for that date.")
        c1, c2, c3 = st.columns(3)
        time_precision = c1.selectbox("How exact is the time", sc.TIME_PRECISION, key="f_tp")
        confidence = c2.selectbox("Confidence", sc.CONFIDENCE, index=1, key="f_conf")
        observer = c3.text_input("Observer", value="McKinley Tysdal", key="f_observer")
        source_type = st.selectbox("Source", ("own_field", "own_trip_report", "photo"), key="f_source")
        st.subheader("Where")
        c1, c2 = st.columns(2)
        peak_id = c1.selectbox("Peak", ("none", *peaks), key="f_peak")
        route_id = c2.selectbox("Route", ("none", *routes), key="f_route")
        c1, c2, c3 = st.columns(3)
        lat = c1.number_input("Latitude (optional)", value=None, min_value=-90.0, max_value=90.0, format="%.5f", key="f_lat")
        lon = c2.number_input("Longitude (optional)", value=None, min_value=-180.0, max_value=180.0, format="%.5f", key="f_lon")
        elev = c3.number_input("Elevation m (optional)", value=None, min_value=0, max_value=5000, key="f_elev")
        c1, c2 = st.columns(2)
        landform = c1.selectbox("Landform", sc.LANDFORMS, index=len(sc.LANDFORMS) - 1, key="f_landform")
        aspect = c2.number_input("Slope aspect, degrees (0 = N, optional)", value=None, min_value=0, max_value=360, key="f_aspect")
        location_note = st.text_input("Location note (optional)", key="f_locnote")
        st.subheader("Wind and snow")
        c1, c2, c3, c4 = st.columns(4)
        wind_speed = c1.number_input("Wind km/h", value=None, min_value=0.0, max_value=250.0, key="f_wspd")
        wind_from = c2.number_input("Wind FROM, degrees", value=None, min_value=0, max_value=360, key="f_wdir")
        wind_method = _opt(c3, "Measured or estimated", sc.WIND_METHODS, "f_wmethod")
        wind_kind = _opt(c4, "Sustained or gust", sc.WIND_KINDS, "f_wkind")
        c1, c2, c3 = st.columns(3)
        surface = c1.selectbox("Surface", sc.SURFACE_TYPES, index=len(sc.SURFACE_TYPES) - 1, key="f_surface")
        penetration = c2.number_input("Penetration cm", value=None, min_value=0, max_value=300, key="f_pen")
        new_snow = c3.number_input("New snow cm", value=None, min_value=0, max_value=500, key="f_new")
        signs = st.multiselect("Signs of wind transport", sc.TRANSPORT_SIGNS, key="f_signs")
        air_temp = st.number_input("Air temperature C (shaded, optional)", value=None, min_value=-60.0, max_value=40.0, key="f_temp")
        c1, c2 = st.columns(2)
        avalanche = c1.selectbox("Avalanches", ("not recorded", "none seen", "seen"), key="f_aval")
        negative = c2.checkbox("This is a negative observation (looked, nothing notable)", key="f_neg")
        quote = st.text_area("Your exact notes, if any (kept word for word as evidence)", key="f_quote")
        submitted = st.form_submit_button("Check and save")
    if not submitted:
        return
    try:
        fields = {
            "source_type": source_type, "observer": observer.strip(),
            "observed_at": of.local_time(day, clock, tz_name), "time_precision": time_precision,
            "confidence": confidence, "sentence": sentence.strip(),
            "peak_id": None if peak_id == "none" else peak_id, "route_id": None if route_id == "none" else route_id,
            "lat": lat, "lon": lon, "elev_m": elev, "landform": landform, "aspect_deg": aspect,
            "location_note": location_note.strip(), "wind_speed_kmh": wind_speed, "wind_from_deg": wind_from,
            "wind_method": wind_method, "wind_kind": wind_kind, "air_temp_c": air_temp, "surface_type": surface,
            "penetration_cm": penetration, "new_snow_cm": new_snow, "transport_signs": signs,
            "wind_effect": wind_effect, "is_negative": negative,
            "avalanche_seen": {"none seen": False, "seen": True}.get(avalanche),
            "evidence": [{"kind": "quote", "text": quote.strip(), "author": observer.strip()}] if quote.strip() else [],
        }
        if (lat is None) != (lon is None):
            raise sc.ObservationError("give both latitude and longitude, or neither")
        path = of.write_observation(fields, folder)
        n = store_observations(conn, sc.load_file(path))
    except sc.ObservationError as exc:
        st.error(f"Not saved: {exc}")
        return
    st.success(f"Saved and loaded {n} observation: {path.name}")
    st.code(path.read_text(encoding="utf-8"), language="toml")


def page_review_labels(conn) -> None:
    from mountain_software.labels import candidates as lc
    from mountain_software.labels.promote import promote
    from mountain_software.labels.rules import RULES
    from mountain_software.observations.schema import WIND_EFFECTS

    st.header("Review label candidates")
    st.write(
        "Simple word and checkbox rules read Mountain Information Network reports and suggest a wind-effect label. "
        "Nothing counts until you accept it. Accept when the quoted words really describe wind effect on the snow "
        "that day; reject buried old layers, other places, or guesses. Accepted labels become observations "
        "with the report's link (not its text)."
    )
    if not vd._has_table(conn, "label_candidates"):
        st.info("No candidates table yet. Run `uv run mountain labels propose`.")
        return
    s = lc.stats(conn)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("To review", s["by_status"]["todo"])
    c2.metric("Accepted", s["by_status"]["accepted"])
    c3.metric("Rejected", s["by_status"]["rejected"])
    c4.metric("Labels as observations", s["promoted_observations"], help="The B0 vs M1 scoring needs at least 10.")
    c = lc.next_todo(conn)
    if c is None:
        st.success("Nothing left to review. Run `uv run mountain labels propose` after new MIN reports arrive.")
        return
    rule = RULES.get(c["rule_id"])
    where = (f"{c['distance_m']:.0f} m from {c['match_kind']} {c['match_id']}" if c["match_kind"] != "region"
             else f"more than 2 km from any scored point (region {c['region_id']} only)")
    st.subheader(c["title"] or c["submission_id"])
    st.write(f"Observed {c['observed_utc']} · published {c['published_utc'] or 'unknown'} · by {c['author'] or 'unknown'} · {where}")
    st.markdown(f"Suggested label: **{c['proposed_wind_effect']}** · rule `{c['rule_id']}` v{c['rule_version']}"
                + (f": {rule.description}" if rule else ""))
    st.markdown("> " + c["evidence_quote"])
    st.markdown(f"[Open the full report on avalanche.ca]({c['url']})")
    st.map(pd.DataFrame({"lat": [c["lat"]], "lon": [c["lon"]]}), zoom=10, height=260)
    note = st.text_input("Note (optional)", key=f"note_{c['candidate_id']}")
    b1, b2, b3, b4 = st.columns([1, 1, 2, 2])
    action = None
    if b1.button("Accept", key="lab_accept"):
        action = ("accepted", None)
    if b2.button("Reject", key="lab_reject"):
        action = ("rejected", None)
    other = b3.selectbox("Or accept as", WIND_EFFECTS, index=WIND_EFFECTS.index(c["proposed_wind_effect"]), key="lab_other")
    if b4.button("Accept with this label", key="lab_accept_other"):
        action = ("accepted", other)
    if action:
        lc.review(conn, c["candidate_id"], action[0], action[1], note)
        promote(conn, [c["submission_id"]])
        st.rerun()


def page_add_route(conn) -> None:
    from mountain_software import route_upload as ru

    st.header("Add a route from a GPX file")
    st.write(
        "Upload a track. It is checked, saved to a git-ignored folder, added to the route manifest "
        "(never marked for committing) and loaded. The same file twice is refused by its fingerprint."
    )
    manifest = Path(st.session_state.get("manifest_path", ROOT / "data/routes/manifest.toml"))
    regions = vd.region_ids(conn)
    peaks = vd.peak_ids(conn)
    if not regions:
        st.info("Load routes first (Run pipeline > Load routes), so regions and peaks are known.")
        return
    with st.form("add_route"):
        upload = st.file_uploader("GPX file", type=["gpx"], key="r_file")
        name = st.text_input("Route name", key="r_name")
        c1, c2, c3 = st.columns(3)
        region = c1.selectbox("Region", regions, key="r_region")
        peak = c2.selectbox("Peak", ("none", *peaks), key="r_peak")
        shape = c3.selectbox("Shape", ru.ROUTE_SHAPES, key="r_shape")
        kind = st.radio("Whose track", ("third_party", "own"), horizontal=True, key="r_kind",
                        format_func=lambda k: "someone else's (CalTopo, AllTrails, a guidebook...)" if k == "third_party"
                        else "my own recording")
        source = st.text_input("Source (site or device)", key="r_source")
        url = st.text_input("Source link (optional)", key="r_url")
        terms = st.text_area("Terms note (what you may do with this track)", key="r_terms",
                             value="Reference geometry only. Do not redistribute or commit.")
        submitted = st.form_submit_button("Check and add")
    if not submitted:
        return
    if upload is None:
        st.error("Not added: choose a GPX file.")
        return
    try:
        r = ru.add_route(upload.getvalue(), name=name, region_id=region, peak_id=None if peak == "none" else peak,
                         route_shape=shape, source_kind=kind, source=source, source_url=url, terms_note=terms,
                         manifest_path=manifest, conn=conn)
    except (ru.UploadError, ValueError) as exc:
        st.error(f"Not added: {exc}")
        return
    t = r.processed
    st.success(f"Added and loaded route '{r.route_id}': {t.distance_m / 1000:.2f} km, "
               f"+{t.gain_gpx_m:,.0f} m (GPX elevations), {len(t.route_points)} route points.")
    st.caption(f"Saved as {r.file.name}. Next: Run pipeline > Weather cells and Terrain features for it.")


st.header("Input")
own, report, capture, labels, route = st.tabs(["Field observation", "Trip-report link", "Capture a post", "Review labels",
                                               "Add a route"])
with own:
    _own_observation_form(conn)
with report:
    _report_link_form(conn)
with capture:
    _capture_form(conn)
with labels:
    page_review_labels(conn)
with route:
    page_add_route(conn)


footer()
