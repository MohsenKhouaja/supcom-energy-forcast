"""Month-by-month consumption overview, shared by the History and Monthly view pages."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from . import glossary, logic, style


@st.cache_data(show_spinner=False)
def _overview(df: pd.DataFrame) -> pd.DataFrame:
    return logic.month_overview(df[["timestamp", "dEa", "dEr", "S_avg", "is_imputed"]])


def table(df: pd.DataFrame) -> None:
    col = glossary.column
    st.dataframe(_overview(df), hide_index=True, width="stretch", column_config={
        "month": col("Month", "Calendar month (year-month)."),
        "days": col("Days with data (count)", "A month with few days is partial: compare it with care."),
        "kwh": col("Total energy (kWh)", "Sum of dEa, imputed readings included.", "%.0f"),
        "peak_s_kva": col("Peak S_avg (kVA)", "Highest 15-minute apparent power. Good: below the subscription.", "%.1f"),
        "imputed_readings": col("Imputed readings (count)", "Filled-in 15-minute readings. Good: 0."),
        "cos_phi": col("cos φ (non-imputed)", "Power factor of the month from real readings. Good: 0.90 or more.", "%.3f"),
        "kwh_vs_prev_pct": col("Energy vs previous month (%)", "Plus = more energy than the month before.", "%+.1f"),
        "kwh_vs_year_pct": col("Energy vs a year earlier (%)", "Same month last year; empty if there is none.", "%+.1f"),
        "peak_vs_prev_pct": col("Peak vs previous month (%)", "Change of the highest S_avg.", "%+.1f"),
        "peak_vs_year_pct": col("Peak vs a year earlier (%)", "Same month last year; empty if there is none.", "%+.1f"),
    })


def chart(df: pd.DataFrame, selected: str = None) -> None:
    months = _overview(df)
    colours = [style.IMPUTED if m == selected else style.MEASURED for m in months["month"]]
    fig = go.Figure(go.Bar(x=months["month"], y=months["kwh"], marker=dict(color=colours), name="Measured energy",
                           hovertemplate="%{x}: %{y:,.0f} kWh<extra></extra>"))
    fig.update_layout(xaxis_title="Month", yaxis_title="Total energy (kWh)", xaxis_type="category", bargap=0.25)
    marked = f" The red bar is the month chosen below ({selected})." if selected else ""
    style.show(style.finish(fig, 300, legend=False, hover="closest"),
               "Each bar is a month's total consumption; compare heights to see how it evolves." + marked)
