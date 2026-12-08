"""Page 3 - Financial: actual vs predicted bill by tariff line, and the ΔFacture table."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from . import data, logic
from .style import finish

BLUE, ORANGE = "#257de0", "#f47230"
SHOW = ["model", "split", "month", "coverage_pct", "flag", "actual_bill_tnd", "pred_bill_tnd", "error_tnd",
        "error_pct", "kwh_error_pct", "actual_cos_phi", "pred_cos_phi", "pf_steps_error"]


def render(base) -> None:
    st.header("Financial: bill error (ΔFacture)")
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
    model = c1.selectbox("Model", logic.sort_models(delta["model"]), format_func=logic.display_name)
    months = sorted(delta.loc[delta["model"] == model, "month"].unique())
    month = c2.selectbox("Month", months, index=len(months) - 1)
    row = delta[(delta["model"] == model) & (delta["month"] == month)].iloc[0]
    c3.metric("Day coverage", f"{row['days_covered']}/{row['days_in_month']} days", f"{row['coverage_pct']:.0f} %",
              delta_color="off")
    if row["under_95"]:
        st.warning(f"⚠ Partial month: only {row['coverage_pct']:.0f} % of days are covered (below 95 %). "
                   "Both bills use the same covered days with the full monthly premium, so they are not full-month bills.")
    _ledger(row)
    _drivers(row)
    _best_per_month(delta)
    _table(delta)


def _ledger(row: pd.Series) -> None:
    st.subheader(f"{logic.display_name(row['model'])} · {row['month']}: actual vs predicted, by tariff line")
    tariff = None
    actual, pred = logic.month_ledgers(row, tariff)
    a, p = logic.ledger(actual), logic.ledger(pred)
    table = pd.DataFrame({"line": list(a), "actual TND": list(a.values()), "predicted TND": list(p.values())})
    table["error TND"] = table["predicted TND"] - table["actual TND"]
    if abs(float(pred.total) - row["pred_bill_tnd"]) > 0.0015:
        st.warning("The engine recomputation differs from DELTA_FACTURE.csv: the CSV may be stale.")
    left, right = st.columns([2, 3])
    left.dataframe(table, hide_index=True, width="stretch",
                   column_config={c: st.column_config.NumberColumn(format="%.3f") for c in table.columns[1:]})
    lines = table[table["line"] != "Net"]
    fig = go.Figure()
    fig.add_bar(x=lines["line"], y=lines["actual TND"], name="Actual", marker=dict(color=BLUE, line=dict(color="white", width=2)))
    fig.add_bar(x=lines["line"], y=lines["predicted TND"], name="Predicted", marker=dict(color=ORANGE, line=dict(color="white", width=2)))
    fig.update_layout(barmode="group", yaxis_title="TND", bargap=0.3)
    fig.update_xaxes(tickangle=-30)
    right.plotly_chart(finish(fig, 340), width="stretch")
    st.caption("The net is Total 1 (energy + power-factor line) + Total 2 (premium) + Total 3 (TVA, RTT, surtaxe). "
               "Peak demand is not billed; only the subscribed power is.")


def _drivers(row: pd.Series) -> None:
    st.subheader("What drives the error")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Bill error", f"{row['error_tnd']:+,.0f} TND", f"{row['error_pct']:+.1f} %", delta_color="off")
    m2.metric("kWh error", f"{row['kwh_error_pct']:+.1f} %", help="Predicted vs actual monthly energy.")
    m3.metric("cos φ", f"{row['pred_cos_phi']:.2f} vs {row['actual_cos_phi']:.2f}", f"{row['cos_phi_error']:+.2f}",
              delta_color="off", help="Predicted vs actual, rounded to 2 decimals as on the invoice.")
    m4.metric("Power-factor steps", f"{row['pf_steps_error']:+d}", help="Each step is 0.5 % of the energy charge.")
    st.caption("Energy error moves the bill almost one-for-one; the cos φ line is smaller (each 0.01 is 0.5 % of energy).")


def _best_per_month(delta: pd.DataFrame) -> None:
    st.subheader("Best model per month")
    best = logic.best_model_per_month(delta)
    if best.empty:
        st.info("There are not enough rows to name a best model per month.")
        return
    shown = best.assign(best_model=best["best_model"].map(logic.display_name),
                        runner_up=best["runner_up"].map(lambda m: logic.display_name(m) if m else ""),
                        note=best["partial"].map({True: "⚠ partial month (<95 %)", False: ""}))
    st.dataframe(shown[["month", "split", "best_model", "abs_error_tnd", "error_pct", "runner_up", "models", "note"]],
                 hide_index=True, width="stretch",
                 column_config={"abs_error_tnd": st.column_config.NumberColumn("absolute error (TND)", format="%.0f"),
                                "error_pct": st.column_config.NumberColumn("signed error (%)", format="%+.1f"),
                                "models": st.column_config.NumberColumn("models compared")})
    wins = best[~best["partial"]]["best_model"].value_counts()
    if not wins.empty:
        st.caption("Full-coverage months won: " + ", ".join(f"{logic.display_name(m)} {n}" for m, n in wins.items())
                   + ". The best model is the one with the smallest absolute bill error that month.")


def _table(delta: pd.DataFrame) -> None:
    st.subheader("All months")
    models = logic.sort_models(delta["model"])
    chosen = st.multiselect("Models", models, default=models, format_func=logic.display_name)
    d = delta[delta["model"].isin(chosen)].copy()
    d["flag"] = d["under_95"].map({True: "⚠ partial (<95 %)", False: ""})
    d["model"] = d["model"].map(logic.display_name)
    st.dataframe(d[[c for c in SHOW if c in d.columns]], hide_index=True, width="stretch",
                 column_config={"coverage_pct": st.column_config.ProgressColumn("coverage", min_value=0, max_value=100, format="%.0f %%")})
    full = d[~d["under_95"]]
    if full.empty:
        st.info("No month reaches 95 % coverage for these models.")
        return
    from smartgrid.billing.delta_facture import summarize

    s = summarize(full.drop(columns=["coverage_pct", "under_95", "flag"]).assign(coverage=full["coverage_pct"] / 100))
    s["model"] = s["model"].map(logic.display_name)
    st.markdown("**Headline: months with at least 95 % coverage only**")
    st.dataframe(s[s["split"] == "all"][["model", "months", "mape_pct", "mean_error_pct", "mae_tnd", "mean_kwh_error_pct"]],
                 hide_index=True, width="stretch")
    n_part = int(d.drop_duplicates(["split", "month"])["under_95"].sum())
    st.caption(f"{n_part} partial month(s) are excluded from the headline and flagged above.")
