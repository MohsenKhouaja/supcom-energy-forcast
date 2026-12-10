"""Page 1 - History: EM_VIRTUAL consumption with range, resampling and imputed overlay."""

from __future__ import annotations

import datetime as dt

import plotly.graph_objects as go
import streamlit as st

from . import data, glossary, logic, style

CHANNELS = {"dEa": "Active energy dEa (kWh)", "P_avg": "Average active power P_avg (kW)",
            "S_avg": "Average apparent power S_avg (kVA)"}
STEP_NAMES = {"15 min": "15-minute step", "Hourly": "hour", "Daily": "day"}
UNITS = {"dEa": "kWh", "P_avg": "kW", "S_avg": "kVA"}
Y_TITLES = {"dEa": "Energy (kWh)", "P_avg": "Active power (kW)", "S_avg": "Apparent power (kVA)"}
MAX_POINTS = 20000


def render(base) -> None:
    st.header("History: measured electricity use")
    glossary.page_intro("History")
    df = data.load_em_virtual(base)
    if df is None or df.empty:
        st.info("`data/processed/em_virtual.parquet` was not found, so there is no history to show.")
        return
    first, last = df["timestamp"].min().date(), df["timestamp"].max().date()
    c1, c2, c3 = st.columns([2, 1.5, 2])
    picked = c1.date_input("Date range to show", value=(max(first, last - dt.timedelta(days=13)), last),
                           min_value=first, max_value=last,
                           help="Pick a start and an end date. The charts and totals below cover these days.")
    freq = c2.radio("Time covered by each point", list(logic.FREQ), horizontal=True, index=1,
                    help="15 min shows the raw readings. Hourly and Daily add up energy and average the power.")
    shown = c3.multiselect("Quantities to chart", list(CHANNELS), default=list(CHANNELS), format_func=CHANNELS.get,
                           help="Each selected quantity gets its own chart.")
    overlay = st.checkbox("Mark imputed (gap-filled) data", value=True,
                          help="Imputed = the meter export had a gap and the value was filled in.")
    start, end = (picked[0], picked[-1]) if isinstance(picked, (tuple, list)) and picked else (first, last)
    window = df[(df["timestamp"] >= str(start)) & (df["timestamp"] < str(end + dt.timedelta(days=1)))]
    if window.empty:
        st.warning("No readings in this date range.")
    elif not shown:
        st.info("Select at least one quantity to chart.")
    else:
        series = logic.resample(window, freq)
        if len(series) > MAX_POINTS:
            st.warning(f"{len(series):,} points is too many to draw; choose a shorter range or a longer time per point.")
        else:
            glossary.showing(f"{start:%d %b %Y} to {end:%d %b %Y}", ", ".join(shown),
                             f"one point per {STEP_NAMES[freq]}",
                             "imputed data marked" if overlay else "imputed data not marked")
            if overlay:
                st.markdown(glossary.IMPUTED_LEGEND)
            for channel in shown:
                _timeseries(series, channel, freq, overlay)
            n_imp = int(window["is_imputed"].sum())
            m1, m2, m3 = st.columns(3)
            m1.metric("Active energy in this range", f"{window['dEa'].sum():,.0f} kWh",
                      help="Sum of dEa over the selected days, imputed readings included.")
            m2.metric("15-minute readings", f"{len(window):,}", help="A full day has 96 readings.")
            m3.metric("Imputed readings", f"{n_imp:,}", f"{100 * n_imp / len(window):.1f} %", delta_color="off",
                      help="Readings that were filled in, and their share of all readings. Lower is better.")
            with st.expander("Table view: the charted values"):
                st.dataframe(series, width="stretch", column_config=_series_columns(freq))
    st.subheader("Active energy per month (kWh)")
    glossary.showing("the whole history, one bar per month (not affected by the controls above)")
    _monthly(logic.monthly_kwh(df))


def _title(channel: str, freq: str) -> str:
    if channel == "dEa":
        return f"Active energy per {STEP_NAMES[freq]} (kWh)"
    return glossary.channel_title(channel)


def _how_to_read(channel: str, freq: str) -> str:
    step = STEP_NAMES[freq]
    return {
        "dEa": f"Each point is the energy used during one {step}; higher means more consumption.",
        "P_avg": f"The useful power drawn, averaged over each {step}; spikes are moments of high demand.",
        "S_avg": f"The total power drawn, averaged over each {step}; this is the quantity limited by the "
                 "subscribed power.",
    }[channel]


def _series_columns(freq: str) -> dict:
    step = STEP_NAMES[freq]
    return {
        "_index": glossary.column("Start of period", f"Date and time of the {step}."),
        "dEa": glossary.column("Active energy (kWh)", f"Energy used in the {step}. Depends on activity on site."),
        "P_avg": glossary.column("Average active power (kW)", f"Useful power averaged over the {step}."),
        "S_avg": glossary.column("Average apparent power (kVA)",
                                 f"Total power averaged over the {step}. Good: well below the subscribed power."),
        "imputed_rows": glossary.column("Imputed readings (count)",
                                        "15-minute readings in this period that were filled in. Good: 0."),
    }


def _timeseries(series, channel: str, freq: str, overlay: bool) -> None:
    unit = UNITS[channel]
    st.subheader(_title(channel, freq))
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=series.index, y=series[channel], mode="lines", name="Measured",
                             line=dict(color=style.MEASURED, width=1.8),
                             hovertemplate=f"Measured: %{{y:,.1f}} {unit}<extra></extra>"))
    if overlay:
        imp = series[series["imputed_rows"] > 0]
        fig.add_trace(go.Scatter(x=imp.index, y=imp[channel], mode="markers", name="Includes imputed (gap-filled) data",
                                 marker=dict(color=style.IMPUTED, size=8, symbol="diamond"),
                                 hovertemplate=f"Includes imputed data: %{{y:,.1f}} {unit}<extra></extra>"))
    fig.update_layout(xaxis_title="Date and time", yaxis_title=Y_TITLES[channel])
    marked = " Red diamonds include gap-filled readings, so treat them as estimates." if overlay else ""
    style.show(style.finish(fig, 320), _how_to_read(channel, freq) + marked)


def _monthly(m) -> None:
    fig = go.Figure()
    fig.add_bar(x=m["month"], y=m["observed_kwh"], name="Measured readings", marker=dict(color=style.MEASURED),
                hovertemplate="Measured: %{y:,.0f} kWh<extra></extra>")
    fig.add_bar(x=m["month"], y=m["imputed_kwh"], name="Imputed (gap-filled) readings",
                marker=dict(color=style.IMPUTED), hovertemplate="Imputed: %{y:,.0f} kWh<extra></extra>")
    fig.update_layout(barmode="stack", xaxis_title="Month", yaxis_title="Active energy (kWh)", bargap=0.25,
                      xaxis_type="category")
    style.show(style.finish(fig, 360), "Each bar is one month's total energy. The red part comes from gap-filled "
                                       "readings: the taller it is, the less certain that month's total.")
