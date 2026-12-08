"""Page 1 - History: EM_VIRTUAL consumption with range, resampling and imputed overlay."""

from __future__ import annotations

import datetime as dt

import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from . import data, logic
from .style import finish

CHANNELS = {"dEa": "Energy dEa (kWh)", "P_avg": "Active power P_avg (kW)", "S_avg": "Apparent power S_avg (kVA)"}
MAX_POINTS = 20000
BLUE, ORANGE = "#257de0", "#f47230"


def render(base) -> None:
    st.header("History")
    df = data.load_em_virtual(base)
    if df is None or df.empty:
        st.info("`data/processed/em_virtual.parquet` was not found, so there is no history to show.")
        return
    first, last = df["timestamp"].min().date(), df["timestamp"].max().date()
    c1, c2, c3 = st.columns([2, 1.5, 2])
    picked = c1.date_input("Date range", value=(max(first, last - dt.timedelta(days=13)), last),
                           min_value=first, max_value=last)
    freq = c2.radio("Resample", list(logic.FREQ), horizontal=True, index=1)
    shown = c3.multiselect("Channels", list(CHANNELS), default=list(CHANNELS), format_func=CHANNELS.get)
    overlay = st.checkbox("Highlight imputed intervals", value=True,
                          help="Imputed = the meter export had a gap and the value was filled in.")
    start, end = (picked[0], picked[-1]) if isinstance(picked, (tuple, list)) and picked else (first, last)
    window = df[(df["timestamp"] >= str(start)) & (df["timestamp"] < str(end + dt.timedelta(days=1)))]
    if window.empty:
        st.warning("No readings in this date range.")
    elif not shown:
        st.info("Select at least one channel.")
    else:
        series = logic.resample(window, freq)
        if len(series) > MAX_POINTS:
            st.warning(f"{len(series):,} points is too many to draw; choose a shorter range or coarser resampling.")
        else:
            _timeseries(series, shown, overlay)
            n_imp = int(window["is_imputed"].sum())
            m1, m2, m3 = st.columns(3)
            m1.metric("Energy in range", f"{window['dEa'].sum():,.0f} kWh")
            m2.metric("Readings", f"{len(window):,}")
            m3.metric("Imputed readings", f"{n_imp:,}", f"{100 * n_imp / len(window):.1f} %", delta_color="off")
            with st.expander("Table view"):
                st.dataframe(series, width="stretch")
    st.subheader("Monthly energy")
    _monthly(logic.monthly_kwh(df))


def _timeseries(series, shown, overlay) -> None:
    fig = make_subplots(rows=len(shown), cols=1, shared_xaxes=True, vertical_spacing=0.06,
                        subplot_titles=[CHANNELS[c] for c in shown])
    for i, ch in enumerate(shown, start=1):
        fig.add_trace(go.Scatter(x=series.index, y=series[ch], mode="lines", name="Measured",
                                 line=dict(color=BLUE, width=2), legendgroup="m", showlegend=i == 1), row=i, col=1)
        if overlay:
            imp = series[series["imputed_rows"] > 0]
            fig.add_trace(go.Scatter(x=imp.index, y=imp[ch], mode="markers", name="Contains imputed readings",
                                     marker=dict(color=ORANGE, size=8, line=dict(color="white", width=1.5)),
                                     legendgroup="i", showlegend=i == 1), row=i, col=1)
    st.plotly_chart(finish(fig, 230 * len(shown) + 60), width="stretch")


def _monthly(m) -> None:
    fig = go.Figure()
    fig.add_bar(x=m["month"], y=m["observed_kwh"], name="Observed", marker=dict(color=BLUE, line=dict(color="white", width=2)))
    fig.add_bar(x=m["month"], y=m["imputed_kwh"], name="Imputed", marker=dict(color=ORANGE, line=dict(color="white", width=2)))
    fig.update_layout(barmode="stack", yaxis_title="kWh", bargap=0.25)
    st.plotly_chart(finish(fig, 340), width="stretch")
    st.caption("Stacked: energy from observed readings plus energy attributed to imputed readings.")
