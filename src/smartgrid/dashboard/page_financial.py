"""Page 3 - Financial: actual vs predicted bill by tariff line, and the ΔFacture table."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from . import data, glossary, logic, style

SHOW = ["model", "split", "month", "coverage_pct", "flag", "actual_bill_tnd", "pred_bill_tnd", "error_tnd",
        "error_pct", "kwh_error_pct", "actual_cos_phi", "pred_cos_phi", "pf_steps_error"]


def render(base) -> None:
    st.header("Financial: bill error (ΔFacture)")
    glossary.page_intro("Financial")
    st.markdown(glossary.SPLIT_NOTE)
    _tariff_note()
    raw = data.load_delta(base)
    if raw is None or raw.empty:
        st.info("`reports/DELTA_FACTURE.csv` was not found. Generate it with "
                "`python -m smartgrid.billing.delta_facture`.")
        return
    try:
        import smartgrid.billing  # noqa: F401
    except ImportError:
        st.error("The billing engine (`smartgrid.billing`) could not be imported.")
        return
    needed = {"model", "split", "month", "days_covered", "days_in_month", "actual_kwh", "pred_kwh", "actual_kvarh",
              "pred_kvarh", "actual_max_s_kva", "pred_max_s_kva", "actual_bill_tnd", "pred_bill_tnd", "error_tnd",
              "error_pct", "kwh_error_pct", "cos_phi_error", "pf_steps_error", "actual_cos_phi", "pred_cos_phi"}
    if needed - set(raw.columns):
        st.warning("`DELTA_FACTURE.csv` is an older format (missing " + ", ".join(sorted(needed - set(raw.columns)))
                   + "). Regenerate it with `python -m smartgrid.billing.delta_facture`.")
        return
    delta = logic.with_coverage(raw)
    c1, c2, c3 = st.columns(3)
    model = c1.selectbox("Forecasting model", logic.sort_models(delta["model"]), format_func=logic.display_name,
                         help="The bill is recomputed from this model's forecast consumption.")
    months = sorted(delta.loc[delta["model"] == model, "month"].unique())
    month = c2.selectbox("Billing month", months, index=len(months) - 1,
                         help="Only months with forecasts from this model are listed.")
    row = delta[(delta["model"] == model) & (delta["month"] == month)].iloc[0]
    c3.metric("Days covered by the forecast", f"{row['days_covered']}/{row['days_in_month']} days",
              f"{row['coverage_pct']:.0f} %", delta_color="off",
              help="Coverage. Good: 95 % or more; below that the month is partial.")
    glossary.showing(logic.display_name(model), f"month {month}",
                     f"{glossary.split_name(row['split']).lower()} split")
    if row["under_95"]:
        st.warning(f"⚠ Partial month: only {row['coverage_pct']:.0f} % of days are covered (below 95 %). "
                   "Both bills use the same covered days with the full monthly premium, so they are not full-month bills.")
    _ledger(row)
    _drivers(row)
    _best_per_month(delta)
    _table(delta)


def _tariff_note() -> None:
    """The tariff constants, read from the same configuration the billing engine uses."""
    try:
        from smartgrid.billing import load_tariff

        t = load_tariff()
        pf = t.power_factor
        invoice_net = float(t.golden_invoice["net_tnd"])
    except Exception:  # the note is informative only; a broken tariff file must not take the page down
        st.warning("The tariff configuration could not be read.")
        return
    st.info(
        "**Tariff constants used** (STEG medium voltage, uniform rate)\n\n"
        f"- Energy: {float(t.energy_mill_per_kwh) / 1000:.3f} TND per kWh\n"
        f"- Power premium: {float(t.power_premium_mill_per_kva_month) / 1000:.3f} TND per kVA per month, on "
        f"{float(t.subscribed_power_kva):,.0f} kVA subscribed\n"
        f"- Municipal surtaxe: {float(t.surtaxe_mill_per_kwh) / 1000:.3f} TND per kWh\n"
        f"- TVA (value-added tax): {float(t.tva_pct):g} %\n"
        f"- RTT contribution: {float(t.rtt_contribution_tnd):.3f} TND, fixed\n"
        f"- Power factor: {float(pf.adjustment_pct_per_step):g} % of the energy charge per {float(pf.step):g} of "
        f"cos φ away from {float(pf.reference):.2f} (penalty below, bonus above)\n\n"
        f"**The September 2026 STEG invoice is reproduced exactly** (net {invoice_net:,.3f} TND)."
    )


def _ledger(row: pd.Series) -> None:
    st.subheader(f"Monthly bill by tariff line (TND): {logic.display_name(row['model'])}, {row['month']}")
    tariff = None
    actual, pred = logic.month_ledgers(row, tariff)
    a, p = logic.ledger(actual), logic.ledger(pred)
    table = pd.DataFrame({"line": list(a), "actual TND": list(a.values()), "predicted TND": list(p.values())})
    table["error TND"] = table["predicted TND"] - table["actual TND"]
    if abs(float(pred.total) - row["pred_bill_tnd"]) > 0.0015:
        st.warning("The engine recomputation differs from DELTA_FACTURE.csv: the CSV may be stale.")
    st.dataframe(table, hide_index=True, width="stretch", column_config={
        "line": glossary.column("Tariff line", "One line of the invoice; 'Net' is the amount to pay."),
        "actual TND": glossary.column("From measured use (TND)", "Bill computed from the meter readings.", "%.3f"),
        "predicted TND": glossary.column("From forecast (TND)", "Bill computed from the model's forecast.", "%.3f"),
        "error TND": glossary.column("Difference (TND)", "Forecast minus measured. Good: close to 0.", "%.3f"),
    })
    lines = table[table["line"] != "Net"]
    fig = go.Figure()
    fig.add_bar(x=lines["line"], y=lines["actual TND"], name="Bill from measured use", marker=dict(color=style.MEASURED),
                hovertemplate="Measured: %{y:,.3f} TND<extra></extra>")
    fig.add_bar(x=lines["line"], y=lines["predicted TND"], name=logic.forecast_label(row["model"]),
                marker=dict(color=logic.model_colour(row["model"])),
                hovertemplate="Forecast: %{y:,.3f} TND<extra></extra>")
    fig.update_layout(barmode="group", xaxis_title="Tariff line", yaxis_title="Amount (TND)", bargap=0.3)
    fig.update_xaxes(tickangle=-30)
    style.show(style.finish(fig, 420), "Each pair of bars is one invoice line; the closer their heights, the "
                                       "better the forecast. A negative bar is a bonus that lowers the bill.")
    st.caption("The net is Total 1 (energy + power-factor line) + Total 2 (premium) + Total 3 (TVA, RTT, surtaxe). "
               "Peak demand is not billed; only the subscribed power is.")


def _drivers(row: pd.Series) -> None:
    st.subheader("What drives the error")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Bill error (ΔFacture)", f"{row['error_tnd']:+,.0f} TND", f"{row['error_pct']:+.1f} %",
              delta_color="off", help="Forecast bill minus measured bill. Good: close to 0.")
    m2.metric("Energy forecast error (kWh)", f"{row['kwh_error_pct']:+.1f} %",
              help="Forecast vs measured monthly energy. Good: close to 0 %.")
    m3.metric("cos φ: forecast vs measured", f"{row['pred_cos_phi']:.2f} vs {row['actual_cos_phi']:.2f}",
              f"{row['cos_phi_error']:+.2f}", delta_color="off",
              help="Rounded to 2 decimals as on the invoice. Good: the two values match.")
    m4.metric("Power-factor billing steps off", f"{row['pf_steps_error']:+d}",
              help="Each step is 0.01 of cos φ, worth 0.5 % of the energy charge. Good: 0.")
    st.caption("Energy error moves the bill almost one-for-one; the cos φ line is smaller (each 0.01 is 0.5 % of energy).")


def _best_per_month(delta: pd.DataFrame) -> None:
    st.subheader("Best model per month")
    best = logic.best_model_per_month(delta)
    if best.empty:
        st.info("There are not enough rows to name a best model per month.")
        return
    glossary.showing("every month and every model", "best = smallest bill error in TND")
    shown = best.assign(best_model=best["best_model"].map(logic.display_name),
                        runner_up=best["runner_up"].map(lambda m: logic.display_name(m) if m else ""),
                        note=best["partial"].map({True: "⚠ partial month (<95 %)", False: ""}))
    col = glossary.column
    st.dataframe(shown[["month", "split", "best_model", "abs_error_tnd", "error_pct", "runner_up", "models", "note"]],
                 hide_index=True, width="stretch",
                 column_config={
                     "month": col("Month", "Billing month (year-month)."),
                     "split": col("Data period", "val = validation; test = descriptive only."),
                     "best_model": col("Best model", "Model whose forecast bill was closest to the measured bill."),
                     "abs_error_tnd": col("Bill error, size (TND)", "How far off, ignoring direction. Good: low.",
                                          "%.0f"),
                     "error_pct": col("Bill error, signed (%)", "Plus = forecast bill too high. Good: close to 0.",
                                      "%+.1f"),
                     "runner_up": col("Second best model", "The next closest model."),
                     "models": col("Models compared (count)", "How many models had a forecast that month."),
                     "note": col("Note", "Flags months with less than 95 % of days covered."),
                 })
    wins = best[~best["partial"]]["best_model"].value_counts()
    if not wins.empty:
        st.caption("Full-coverage months won: " + ", ".join(f"{logic.display_name(m)} {n}" for m, n in wins.items())
                   + ". The best model is the one with the smallest absolute bill error that month.")


def _table(delta: pd.DataFrame) -> None:
    st.subheader("All months")
    models = logic.sort_models(delta["model"])
    chosen = st.multiselect("Models to list", models, default=models, format_func=logic.display_name,
                            help="Filters this table and the summary under it.")
    glossary.showing(f"{len(chosen)} of {len(models)} models", "all months")
    d = delta[delta["model"].isin(chosen)].copy()
    d["flag"] = d["under_95"].map({True: "⚠ partial (<95 %)", False: ""})
    d["model"] = d["model"].map(logic.display_name)
    col = glossary.column
    st.dataframe(d[[c for c in SHOW if c in d.columns]], hide_index=True, width="stretch", column_config={
        "model": col("Model", "Name of the forecasting method."),
        "split": col("Data period", "val = validation; test = descriptive only."),
        "month": col("Month", "Billing month (year-month)."),
        "coverage_pct": st.column_config.ProgressColumn(
            "Days covered (%)", min_value=0, max_value=100, format="%.0f %%",
            help="Share of days with a forecast. Good: 95 % or more."),
        "flag": col("Warning", "Flags months with less than 95 % of days covered."),
        "actual_bill_tnd": col("Bill from measured use (TND)", "Bill computed from the meter readings."),
        "pred_bill_tnd": col("Bill from forecast (TND)", "Bill computed from the model's forecast."),
        "error_tnd": col("Bill error (TND)", "Forecast minus measured. Good: close to 0."),
        "error_pct": col("Bill error (%)", "Bill error as a share of the measured bill. Good: close to 0."),
        "kwh_error_pct": col("Energy error (%)", "Forecast minus measured energy. Good: close to 0."),
        "actual_cos_phi": col("cos φ, measured", "Power factor from the meter. 0.90 or more avoids a penalty."),
        "pred_cos_phi": col("cos φ, forecast", "Power factor implied by the forecast. Good: equals the measured one."),
        "pf_steps_error": col("Power-factor steps off", "Billing steps of 0.01 between the two cos φ. Good: 0."),
    })
    full = d[~d["under_95"]]
    if full.empty:
        st.info("No month reaches 95 % coverage for these models.")
        return
    from smartgrid.billing.delta_facture import summarize

    s = summarize(full.drop(columns=["coverage_pct", "under_95", "flag"]).assign(coverage=full["coverage_pct"] / 100))
    s["model"] = s["model"].map(logic.display_name)
    st.markdown("**Headline: months with at least 95 % coverage only**")
    st.dataframe(s[s["split"] == "all"][["model", "months", "mape_pct", "mean_error_pct", "mae_tnd", "mean_kwh_error_pct"]],
                 hide_index=True, width="stretch", column_config={
                     "model": col("Model", "Name of the forecasting method."),
                     "months": col("Months counted", "Full-coverage months, validation and test together."),
                     "mape_pct": col("Average bill error, size (%)", "MAPE of the monthly bill. Good: low."),
                     "mean_error_pct": col("Average bill error, signed (%)",
                                           "Shows a bias: plus = bills too high. Good: close to 0."),
                     "mae_tnd": col("Average bill error, size (TND)", "Typical miss per month. Good: low."),
                     "mean_kwh_error_pct": col("Average energy error, signed (%)",
                                               "Bias of the energy forecast. Good: close to 0."),
                 })
    n_part = int(d.drop_duplicates(["split", "month"])["under_95"].sum())
    st.caption(f"{n_part} partial month(s) are excluded from the headline and flagged above.")
