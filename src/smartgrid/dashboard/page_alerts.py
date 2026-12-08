"""Page 4 - Alerts, each with a plain-language meaning."""

from __future__ import annotations

import plotly.graph_objects as go
import streamlit as st

from . import data, logic
from .style import finish

BLUE, ORANGE, RED = "#257de0", "#f47230", "#ec4647"


def render(base) -> None:
    st.header("Alerts")
    df = data.load_em_virtual(base)
    _power_factor(df)
    st.divider()
    _forecast_s(base, df)
    st.divider()
    _imputed(df)


def _power_factor(df) -> None:
    st.subheader("Power factor below 0.90")
    st.caption("**Meaning:** cos φ compares useful power with total power. STEG adds 0.5 % to the energy charge for "
               "every 0.01 below 0.90 (and gives a bonus above it). Computed from the real meter readings only; "
               "imputed rows are left out.")
    if df is None or df.empty:
        st.info("`data/processed/em_virtual.parquet` was not found, so cos φ cannot be computed.")
        return
    if df["is_imputed"].all():
        st.info("Every reading is imputed; there is nothing to compute from.")
        return
    monthly, daily = logic.cos_phi_table(df, "M"), logic.cos_phi_table(df, "D")
    low = monthly[monthly["below_threshold"]]
    if low.empty:
        st.success("No month is below 0.90.")
    else:
        worst = low.loc[low["cos_phi"].idxmin()]
        st.error(f"🔴 {len(low)} month(s) below 0.90, worst {worst['period']} at {worst['cos_phi']:.2f} "
                 f"(a penalty of {int(round((logic.PF_THRESHOLD - round(worst['cos_phi'], 2)) / 0.01)) * 0.5:.1f} % on that month's energy).")
    fig = go.Figure()
    fig.add_bar(x=monthly["period"], y=monthly["cos_phi"], name="Monthly cos φ",
                marker=dict(color=[RED if b else BLUE for b in monthly["below_threshold"]], line=dict(color="white", width=2)))
    fig.add_hline(y=logic.PF_THRESHOLD, line=dict(color=logic.INK, width=1.5, dash="dash"),
                  annotation_text="0.90 limit", annotation_font_color=logic.MUTED)
    fig.update_layout(yaxis=dict(range=[max(0.5, monthly["cos_phi"].min() - 0.05), 1.01], title="cos φ"), bargap=0.25)
    st.plotly_chart(finish(fig, 320, legend=False), width="stretch")
    n_days = int(daily["below_threshold"].sum())
    with st.expander(f"Days below 0.90 ({n_days}) and monthly table"):
        st.dataframe(daily[daily["below_threshold"]], hide_index=True, width="stretch")
        st.dataframe(monthly, hide_index=True, width="stretch")


def _forecast_s(base, df) -> None:
    sub = data.subscribed_kva(base)
    st.subheader(f"Forecast apparent power vs the {sub:,.0f} kVA subscription")
    st.caption(f"**Meaning:** S is the total power the site draws. If a forecast window peaks above {sub:,.0f} kVA, "
               f"the model expects the subscription to be exceeded (a possible dépassement); above {0.9 * sub:,.0f} kVA "
               "(90 %) it is close. This is a warning only: no penalty amount is computed, because the formula is unknown.")
    files = data.prediction_files(base)
    if not files:
        st.info("No prediction files were found under `data/predictions/runs/`.")
        return
    key = tuple(sorted((m, s, str(p), p.stat().st_mtime) for (m, s), p in files.items()))
    peaks = data.forecast_s_peaks(key)
    if peaks.empty:
        st.info("The prediction files contain no scored windows.")
        return
    alerts = logic.forecast_s_alerts(peaks, sub)
    if (alerts["windows_above_subscription"] > 0).any():
        bad = alerts[alerts["windows_above_subscription"] > 0]
        st.error("🔴 Forecast S above the subscription: " + ", ".join(f"{logic.display_name(m)} ({s})" for m, s in zip(bad["model"], bad["split"])))
    elif (alerts["windows_90_to_100_pct"] > 0).any():
        st.warning("🟠 Forecast S above 90 % of the subscription for some models.")
    else:
        st.success(f"No model forecasts S above 90 % of {sub:,.0f} kVA. "
                   f"Highest forecast peak: {alerts['peak_forecast_s_kva'].max():,.0f} kVA.")
    if df is not None and not df.empty:
        st.caption(f"For context, the highest measured S_avg in the whole history is {df['S_avg'].max():,.0f} kVA.")
    st.dataframe(alerts.assign(model=alerts["model"].map(logic.display_name)), hide_index=True, width="stretch")
    unavailable = [m for m in logic.MODEL_ORDER if all((m, s) not in files for s in ("val", "test"))]
    if unavailable:
        st.caption("No predictions for: " + ", ".join(logic.display_name(m) for m in unavailable) + ".")


def _imputed(df) -> None:
    st.subheader("Days with imputed data")
    st.caption("**Meaning:** an imputed reading was missing from the meter export and was filled in. Totals and "
               "forecasts that rely on such days are estimates, not measurements.")
    if df is None or df.empty:
        st.info("`data/processed/em_virtual.parquet` was not found.")
        return
    days = logic.imputed_days(df)
    if days.empty:
        st.success("No imputed readings.")
        return
    heavy = days[days["share_pct"] >= 50]
    msg = f"🟠 {len(days)} day(s) contain imputed readings; {len(heavy)} have at least half of their readings imputed."
    (st.warning if len(heavy) else st.info)(msg)
    month = days.groupby(days["day"].dt.to_period("M").astype(str))["imputed_rows"].sum().reset_index()
    fig = go.Figure(go.Bar(x=month["day"], y=month["imputed_rows"], marker=dict(color=ORANGE, line=dict(color="white", width=2))))
    fig.update_layout(yaxis_title="imputed 15-min readings", bargap=0.25)
    st.plotly_chart(finish(fig, 300, legend=False), width="stretch")
    with st.expander("Day list"):
        st.dataframe(days, hide_index=True, width="stretch")
