"""Page 4 - Alerts, each with a plain-language meaning."""

from __future__ import annotations

import plotly.graph_objects as go
import streamlit as st

from . import data, glossary, logic, style


def render(base) -> None:
    st.header("Alerts: what needs attention")
    glossary.page_intro("Alerts")
    st.markdown(glossary.SPLIT_NOTE)
    df = data.load_em_virtual(base)
    _power_factor(df)
    st.divider()
    _forecast_s(base, df)
    st.divider()
    _imputed(df)


def _cos_phi_columns(period: str) -> dict:
    col = glossary.column
    return {
        "period": col(period, f"The {period.lower()} the row summarises."),
        "kwh": col("Active energy (kWh)", "Sum of dEa from real readings."),
        "kvarh": col("Reactive energy (kvarh)", "Sum of dEr from real readings. Good: small next to active energy."),
        "rows": col("Real readings (count)", "15-minute readings used; imputed ones are left out."),
        "cos_phi": col("Power factor cos φ", "Good: 0.90 or more, ideally close to 1."),
        "below_threshold": col("Below 0.90?", "Ticked means a penalty applies. Good: not ticked."),
    }


def _power_factor(df) -> None:
    st.subheader("Monthly power factor cos φ (penalty below 0.90)")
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
    glossary.showing("whole measured history", "one bar per month", "real readings only")
    low = monthly[monthly["below_threshold"]]
    if low.empty:
        st.success("No month is below 0.90.")
    else:
        worst = low.loc[low["cos_phi"].idxmin()]
        st.error(f"🔴 {len(low)} month(s) below 0.90, worst {worst['period']} at {worst['cos_phi']:.2f} "
                 f"(a penalty of {int(round((logic.PF_THRESHOLD - round(worst['cos_phi'], 2)) / 0.01)) * 0.5:.1f} % on that month's energy).")
    fig = go.Figure()
    for name, rows, colour in (("Measured, 0.90 or above (no penalty)", monthly[~monthly["below_threshold"]], style.MEASURED),
                               ("Measured, below 0.90 (penalty)", low, style.WARNING)):
        fig.add_bar(x=rows["period"], y=rows["cos_phi"], name=name, marker=dict(color=colour),
                    hovertemplate="%{x}: cos φ %{y:.3f} (no unit)<extra></extra>")
    fig.add_hline(y=logic.PF_THRESHOLD, line=dict(color=style.REFERENCE, width=1.5, dash="dash"),
                  annotation_text="0.90 limit")
    fig.update_layout(barmode="overlay", bargap=0.25,
                      xaxis=dict(title="Month", type="category", categoryorder="array", categoryarray=list(monthly["period"])),
                      yaxis=dict(range=[max(0.5, monthly["cos_phi"].min() - 0.05), 1.01],
                                 title="Power factor cos φ (no unit)"))
    style.show(style.finish(fig, 360, hover="closest"),
               "Each bar is one month; taller is better. Red bars fall under the dashed 0.90 line and cost a "
               "penalty. The vertical axis does not start at zero.")
    n_days = int(daily["below_threshold"].sum())
    with st.expander(f"Days below 0.90 ({n_days}) and monthly table"):
        st.markdown("**Days below 0.90**")
        st.dataframe(daily[daily["below_threshold"]], hide_index=True, width="stretch",
                     column_config=_cos_phi_columns("Day"))
        st.markdown("**All months**")
        st.dataframe(monthly, hide_index=True, width="stretch", column_config=_cos_phi_columns("Month"))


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
    glossary.showing("every model with exported predictions", "validation and test", "highest forecast S_avg (kVA)")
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
    col = glossary.column
    st.dataframe(alerts.assign(model=alerts["model"].map(logic.display_name)), hide_index=True, width="stretch",
                 column_config={
                     "model": col("Model", "Name of the forecasting method."),
                     "split": col("Data period", "val = validation; test = descriptive only."),
                     "scored_windows": col("Forecasts checked (count)", "Number of 24-hour forecasts examined."),
                     "peak_forecast_s_kva": col("Highest forecast peak (kVA)",
                                                f"Largest S_avg the model forecast. Good: below {0.9 * sub:,.0f} kVA."),
                     "peak_actual_s_kva": col("Highest measured peak (kVA)", "Largest S_avg actually measured."),
                     "headroom_kva": col("Headroom (kVA)",
                                         "Subscription minus the highest forecast peak. Good: large and positive."),
                     "windows_above_subscription": col("Forecasts above subscription (count)", "Good: 0."),
                     "windows_90_to_100_pct": col("Forecasts at 90–100 % (count)",
                                                  "Close to the limit but not over. Good: 0."),
                     "level": col("Alert level", "'ok' means no forecast went above 90 % of the subscription."),
                 })
    bench = data.load_benchmark(base)
    if bench is not None and not bench.empty:
        prepared = logic.prepare_benchmark(bench)
        if ((prepared["model"] == "SVR") & (prepared["status"] == "exceeded 30-minute budget")).any():
            st.caption(glossary.SVR_NOTE)
    unavailable = [m for m in logic.MODEL_ORDER if all((m, s) not in files for s in ("val", "test"))]
    if unavailable:
        st.caption("No predictions for: " + ", ".join(logic.display_name(m) for m in unavailable) + ".")


def _imputed(df) -> None:
    st.subheader("Imputed (gap-filled) readings per month")
    st.caption("**Meaning:** an imputed reading was missing from the meter export and was filled in. Totals and "
               "forecasts that rely on such days are estimates, not measurements.")
    if df is None or df.empty:
        st.info("`data/processed/em_virtual.parquet` was not found.")
        return
    days = logic.imputed_days(df)
    if days.empty:
        st.success("No imputed readings.")
        return
    glossary.showing("whole history", "count of imputed 15-minute readings in each month that has any")
    heavy = days[days["share_pct"] >= 50]
    msg = f"🟠 {len(days)} day(s) contain imputed readings; {len(heavy)} have at least half of their readings imputed."
    (st.warning if len(heavy) else st.info)(msg)
    month = days.groupby(days["day"].dt.to_period("M").astype(str))["imputed_rows"].sum().reset_index()
    fig = go.Figure(go.Bar(x=month["day"], y=month["imputed_rows"], name="Imputed (gap-filled) readings",
                           marker=dict(color=style.IMPUTED),
                           hovertemplate="%{x}: %{y:,.0f} imputed readings<extra></extra>"))
    fig.update_layout(xaxis_title="Month", yaxis_title="Imputed 15-minute readings (count)", bargap=0.25,
                      xaxis_type="category")
    style.show(style.finish(fig, 340, hover="closest"),
               "Taller bars mean more missing data that month (a full day is 96 readings). Months without a bar "
               "had none.")
    with st.expander("Day list"):
        st.dataframe(days, hide_index=True, width="stretch", column_config={
            "day": glossary.column("Day", "A day with at least one imputed reading."),
            "imputed_rows": glossary.column("Imputed readings (count)", "Filled-in readings that day. Good: 0."),
            "rows": glossary.column("All readings (count)", "A full day has 96."),
            "share_pct": glossary.column("Share imputed (%)", "Good: low. 50 % or more makes the day unreliable."),
        })
