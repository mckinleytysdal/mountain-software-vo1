"""Peak page (P5-01)."""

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

conn, db_path = setup_page("Peak")

def route_detail(conn, routes: list[str]) -> None:
    st.subheader("Score a route for any window")
    if not routes:
        st.info("No routes loaded yet.")
        return
    c1, c2, c3 = st.columns(3)
    route = c1.selectbox("Route", routes, index=routes.index("north_victoria") if "north_victoria" in routes else 0)
    day = c2.date_input("Window ends (UTC date)", value=datetime(2026, 11, 9).date())
    hour = c3.number_input("at UTC hour", 0, 23, 18)
    with st.expander("Settings (each one is recorded with the result)"):
        a, b, c = st.columns(3)
        wind = a.selectbox("Wind that drives transport", ["blend", "700hPa", "hybrid", "10m"])
        thr = b.slider("Transport threshold (km/h)", 10, 50, 25)
        dmax = c.selectbox("Upwind search distance (m)", [300.0, 100.0])
    as_of = datetime(day.year, day.month, day.day, int(hour), tzinfo=UTC)
    try:
        res = ex.route_exposure(conn, route, as_of, ex.ExposureParams(wind_level=wind, transport_threshold_kmh=thr, sx_dmax_m=dmax))
    except ValueError as exc:
        st.warning(f"Cannot score this route yet: {exc}")
        return
    ranks = ex.relative_rank([p.m1_net for p in res.points])
    pts = pd.DataFrame(vd.exposure_points(conn, route, "none"))
    pts["index"] = ranks
    pts["loading"] = [p.m1_loading for p in res.points]
    pts["scour"] = [p.m1_scour for p in res.points]
    pts["b0_leeward_fraction"] = [p.b0_leeward_fraction for p in res.points]
    st.caption(vd.window_caption(res.data_age_hours, res.stitched_fraction, max((p.hours_used for p in res.points), default=0)))
    if pts["index"].isna().all():
        st.warning("No result for this window: no hour had wind above the threshold with snow available, so points cannot be ranked.")
    wx = pd.DataFrame(vd.window_weather(conn, route, as_of.strftime("%Y-%m-%dT%H:%M:%SZ")))
    if not wx.empty:
        st.subheader("What the model said in the window")
        st.dataframe(wx, hide_index=True)
    left, right = st.columns([3, 2])
    scale = alt.Scale(domain=[0, 1], range=RAMP)
    base = alt.Chart(pts).encode(
        x=alt.X("lon:Q", scale=alt.Scale(zero=False), title=None), y=alt.Y("lat:Q", scale=alt.Scale(zero=False), title=None),
        tooltip=["km", "elev_m", "landform_class", "aspect", "slope", "index", "loading", "scour", "b0_leeward_fraction"],
    )
    left.altair_chart(base.mark_circle(size=90, stroke="#17212b", strokeWidth=0.5).encode(color=alt.Color("index:Q", scale=scale, title=LABEL)), width="stretch")
    right.altair_chart(
        alt.Chart(pts).mark_bar().encode(x="km:Q", y=alt.Y("index:Q", title=LABEL), color=alt.Color("index:Q", scale=scale, legend=None)),
        width="stretch",
    )
    st.subheader("Why each point got its score")
    st.write("Score = sum over the window of (wind above threshold, to the 4th power) × (snow available) × (shelter from the terrain upwind), then ranked within the route. Loading comes from sheltered hours, scour from exposed hours.")
    st.dataframe(pts[["km", "elev_m", "landform_class", "aspect", "slope", "loading", "scour", "index", "b0_leeward_fraction"]].round(2), hide_index=True)
    if st.button("Save this result to the database"):
        n = ex.store_exposure(conn, res)
        st.success(f"Saved {n} rows (B0 and M1) for {as_of:%Y-%m-%d %H:%M} UTC.")


def exposure_map(conn, peak: str, run: dict | None, summit_run: dict | None = None) -> None:
    from mountain_software.viewer import route_map as rm

    st.subheader("Map")
    points = rm.map_points(conn, run["route_id"], run["as_of_utc"]) if run else []
    points += rm.summit_points(conn, peak, summit_run["as_of_utc"] if summit_run else None)
    if not points:
        st.info("No points to map yet.")
        return
    st.pydeck_chart(rm.deck(points))
    swatches = " ".join(
        f'<span style="display:inline-block;width:14px;height:14px;background:{c};border:1px solid #17212b;'
        f'vertical-align:middle"></span> {label}' for c, label in zip(rm.PALETTE, rm.QUINTILE_LABELS)
    )
    st.markdown(f"**{rm.LEGEND}:** {swatches} "
                f'<span style="display:inline-block;width:14px;height:14px;background:{rm.NO_RANK};'
                f'border:1px solid #17212b;vertical-align:middle"></span> no rank', unsafe_allow_html=True)
    st.caption("Base map: © OpenStreetMap contributors, © CARTO (Streamlit default). Colours step from light teal to deep purple and avoid the avalanche "
               "danger-scale colours. Hover a point for its elevation, aspect, landform, M1, B0 and data age.")


MODEL_COLOURS = ["#4c78a8", "#72b7b2", "#b279a2", "#9d755d"]  # neutral categorical: nothing like the danger scale


def summit_models(conn, peak: str, as_of: datetime) -> None:
    from mountain_software.weather import multimodel as mm

    st.subheader("Four models at summit height, next 48 h")
    hours, meta = mm.table(conn, peak, start=as_of.replace(minute=0, second=0, microsecond=0), hours=48)
    if not hours:
        st.info("No multi-model forecast stored for this peak and time. `uv run mountain weather summit-models` fetches it.")
        return
    z = meta["elev_m"]
    df = pd.DataFrame(mm.meteogram_rows(hours))
    df["valid_utc"] = pd.to_datetime(df["valid_utc"])
    colour = alt.Color("model:N", title="model", scale=alt.Scale(domain=list(mm.MODEL_LABELS.values()), range=MODEL_COLOURS))
    base = alt.Chart(df).encode(x=alt.X("valid_utc:T", title="UTC"), color=colour)
    st.altair_chart(base.mark_line().encode(y=alt.Y("wind_kmh:Q", title=f"wind at {z:.0f} m, km/h"),
                                            tooltip=["valid_utc:T", "model:N", "wind_kmh:Q", "wind_from:N"]),
                    width="stretch")
    st.altair_chart(base.mark_line().encode(y=alt.Y("temperature_c:Q", title=f"temperature at {z:.0f} m, C"),
                                            tooltip=["valid_utc:T", "model:N", "temperature_c:Q"]),
                    width="stretch")
    # Freezing level in metres against the summit (Windy shows it in pressure units; D82).
    summit = alt.Chart(pd.DataFrame({"y": [z], "label": [f"summit {z:.0f} m"]}))
    fz = base.mark_line(point=True).encode(y=alt.Y("freezing_level_m:Q", title="freezing level, m"),
                                           tooltip=["valid_utc:T", "model:N", "freezing_level_m:Q", "freezing_note:N"])
    st.caption(mm.freezing_gaps(mm.meteogram_rows(hours)))
    if df["freezing_level_m"].notna().any():
        st.altair_chart(fz + summit.mark_rule(strokeDash=[4, 4], color="#7d8590").encode(y="y:Q")
                        + summit.mark_text(align="left", dx=4, dy=-6, color="#7d8590").encode(y="y:Q", text="label:N"),
                        width="stretch")
    st.altair_chart(base.mark_line(interpolate="step-after").encode(
        y=alt.Y("snowfall_total_cm:Q", title="model snowfall since the first hour shown, cm"),
        tooltip=["valid_utc:T", "model:N", "snowfall_cm:Q", "snowfall_total_cm:Q"]), width="stretch")
    st.caption(f"ECMWF IFS, GFS, ICON and GEM through Open-Meteo, fetched {meta['fetched_utc']}; free-air values "
               "interpolated between pressure levels to the summit height, not conditions on a slope. Snowfall is each "
               "model's own estimate at its grid point, not a measured depth. Where the lines spread apart the models "
               "disagree, so the forecast is less certain. Weather data by Open-Meteo.com.")

    st.markdown("**One hour, every model**")
    times = [h.valid_time_utc for h in hours]
    pick = st.select_slider("Forecast hour (UTC)", options=times, value=times[0], format_func=lambda t: t[:16].replace("T", " "),
                            key="mm_hour")
    one = df[df["valid_utc"] == pd.Timestamp(pick)].copy()
    one["freezing_level"] = [f"{v:.0f} m" if pd.notna(v) else n.split(" (")[0]
                             for v, n in zip(one["freezing_level_m"], one["freezing_note"], strict=True)]
    st.dataframe(one[["model", "temperature_c", "wind_kmh", "wind_from", "freezing_level", "snowfall_cm"]].round(1),
                 hide_index=True)
    prof = pd.DataFrame(mm.profile(conn, peak, pick))
    if not prof.empty:
        lines = alt.Chart(prof).mark_line(point=True).encode(
            x=alt.X("temperature_c:Q", title="temperature, C"), y=alt.Y("height_m:Q", title="height, m"),
            color=colour, order="height_m:Q",
            tooltip=["model:N", "level_hpa:Q", "height_m:Q", "temperature_c:Q", "wind_kmh:Q", "wind_from:N"])
        zero = alt.Chart(pd.DataFrame({"x": [0]})).mark_rule(strokeDash=[2, 2], color="#7d8590").encode(x="x:Q")
        st.altair_chart(lines + zero + summit.mark_rule(strokeDash=[4, 4], color="#7d8590").encode(y="y:Q"),
                        width="stretch")
        st.caption("Temperature on the 850, 700, 600 and 500 hPa levels at this hour, at each model's own level "
                   "heights. Dashed: the summit and 0 C. Where temperature rises with height there is an inversion: a "
                   "cold valley under a warmer ridge.")


def peak_page(conn) -> None:
    from mountain_software.conditions.brief import render_brief
    from mountain_software.conditions.summary import hourly, summarise

    st.header("Peak")
    peaks = vd.peak_ids(conn)
    if not peaks:
        from common import empty_guidance

        empty_guidance()
        return
    # Optional link parameters, e.g. /Peak?peak=victoria_north&as_of=2026-11-09T18 (used for the README screenshots).
    qp = st.query_params
    want = qp.get("peak", "victoria_north")
    fresh, why = ex.default_as_of(conn)  # now when data is fresh, else the newest hour with stored weather
    try:
        start = datetime.strptime(qp["as_of"], "%Y-%m-%dT%H").replace(tzinfo=UTC) if "as_of" in qp else fresh
    except ValueError:
        st.warning("Ignored the as_of link parameter: use YYYY-MM-DDTHH (UTC).")
        start = fresh
    if "as_of" not in qp:
        st.caption(f"Opened at {why}.")
    c1, c2, c3 = st.columns(3)
    peak = c1.selectbox("Peak", peaks, index=peaks.index(want) if want in peaks else 0, key="pk_peak")
    day = c2.date_input("As of (UTC date)", value=start.date(), key="pk_day")
    hour = c3.number_input("UTC hour", 0, 23, start.hour, key="pk_hour")
    as_of = datetime(day.year, day.month, day.day, int(hour), tzinfo=UTC)
    s = summarise(conn, peak, as_of)
    if s.wind_hours == 0 and not s.snowfall_cm:
        st.warning("No model weather known for this peak at this time. Data health > Collect newest model run fetches it.")
    elif s.data_age_hours is None:
        st.warning("Data age unknown: only stitched archive weather (issue time unknown) was available at this time.")
    elif s.data_age_hours > 36:
        st.warning(f"Old data: the newest model run used is {s.data_age_hours:.0f} h old.")
    else:
        st.success(f"Newest model run used: {s.newest_run_utc} ({s.data_age_hours:.0f} h old).")
    f = s.official_forecast or {}
    if f.get("issued_utc"):
        st.markdown(f"**Official forecast:** [{f['area_title']}]({f['url']}), issued {f['issued_utc']} by {f['owner']}"
                    + ("" if f["valid_at_as_of"] else " (expired at this time)"))
    else:
        st.markdown(f"**Official forecast:** none stored for this time. See [{AVCAN}]({AVCAN}).")
    st.subheader("Conditions brief")
    st.markdown(render_brief(s).markdown)
    st.subheader("Last 72 h at the peak's model cell")
    hrs = pd.DataFrame(hourly(conn, peak, as_of))
    if hrs.empty:
        st.info("No weather known for this peak at this time.")
    else:
        hrs["valid_utc"] = pd.to_datetime(hrs["valid_utc"])
        wind = alt.Chart(hrs).mark_line(color=RAMP[1]).encode(
            x=alt.X("valid_utc:T", title="UTC"), y=alt.Y("wind_700_kmh:Q", title="ridge-top (700 hPa) wind, km/h"),
            tooltip=["valid_utc:T", "wind_700_kmh:Q", "wind_from_deg:Q", "product:N", "issue_utc:N"])
        rule = alt.Chart(pd.DataFrame({"y": [s.transport_threshold_kmh]})).mark_rule(strokeDash=[4, 4], color="#7d8590").encode(y="y:Q")
        snow = alt.Chart(hrs).mark_bar(color="#6f8fbf").encode(
            x=alt.X("valid_utc:T", title="UTC"), y=alt.Y("snowfall_cm:Q", title="model snowfall per hour, cm"),
            tooltip=["valid_utc:T", "snowfall_cm:Q", "summit_temp_c:Q"])
        st.altair_chart(wind + rule, width="stretch")
        st.caption(f"Dashed line: {s.transport_threshold_kmh:.0f} km/h, the wind above which snow starts to move (M1 setting).")
        st.altair_chart(snow, width="stretch")
    summit_models(conn, peak, as_of)
    st.subheader("Exposure points where B0 and M1 agree")
    if s.top_points:
        st.caption(f"Route: stored run {s.exposure_run['route_id']} as of {s.exposure_run['as_of_utc']}; {LABEL}, "
                   "rank 0..1 within the route.")
        st.dataframe(pd.DataFrame(s.top_points), hide_index=True)
    if s.summit_points:
        st.caption(f"Summit grid: stored run as of {s.summit_run['as_of_utc']}; {LABEL}, rank 0..1 within the summit grid "
                   "(49 points on rings around the summit, not a route).")
        st.dataframe(pd.DataFrame(s.summit_points), hide_index=True)
    if not s.top_points and not s.summit_points:
        st.info("No stored exposure run for this peak ending by this time. Data health > Score every route and "
                "summit grid stores one; a route can also be scored below.")
    exposure_map(conn, peak, s.exposure_run, s.summit_run)
    with st.expander(f"Summary and its {len(s.caveats)} caveats (raw)"):
        st.json(s.as_dict())
    routes = vd.route_ids(conn, peak)
    if routes:
        route_detail(conn, routes)


peak_page(conn)


footer()
