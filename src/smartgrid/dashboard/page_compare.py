"""Page - Compare models: rank, month by month, heatmap and head-to-head, with parameters chosen by the user."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from . import data, glossary, logic, style

SPLIT_CHOICES = {"val": "Validation", "test": "Test (descriptive only)", "both": "Both together"}
BASES = {
    "paired": "All origins, as in the benchmark (paired with daily seasonal-naive)",
    "daily": "Daily 00:00 origins, day-ahead",
}
MARKERS = ("circle", "square", "diamond", "triangle-up", "cross", "x")
NOT_EVALUATED = "not evaluated (exceeded budget)"


def metric_name(metric: str, channel: str) -> str:
    label = logic.COMPARE_METRICS[metric][0]
    if metric in ("mae", "rmse"):
        return f"{label} on {channel} ({glossary.CHANNELS[channel][1]})"
    if metric in ("pde_s", "peak_ratio"):
        return f"{label}, apparent power S_avg" if metric == "peak_ratio" else f"{label}, apparent power"
    return f"{label} on {channel}"


def _better(metric: str) -> str:
    return {"low": "lower is better", "high": "higher is better",
            "one": "closer to 1.0 is better"}[logic.COMPARE_METRICS[metric][2]]


def render(base) -> None:
    st.header("Compare models: your parameters")
    glossary.page_intro("Compare models")
    st.markdown(glossary.SPLIT_NOTE)
    files = data.prediction_files(base)
    if not files:
        st.info("No prediction files were found under `data/predictions/runs/`, so there is nothing to compare.")
        return
    c1, c2, c3 = st.columns(3)
    split = c1.radio("Data period (split)", list(SPLIT_CHOICES), format_func=SPLIT_CHOICES.get, key="cm_split",
                     help="Validation is used to compare models. Test is descriptive only.")
    channel = c2.selectbox("Quantity (target)", list(glossary.CHANNELS), format_func=glossary.channel_title,
                           key="cm_target", help="The quantity whose forecast errors are measured.")
    metric = c3.selectbox("Metric", list(logic.COMPARE_METRICS), format_func=lambda m: logic.COMPARE_METRICS[m][0],
                          key="cm_metric",
                          help="WAPE, MAE, RMSE and R² use the chosen quantity. PDE_S and peak ratio are about "
                               "daily peaks of apparent power.")
    basis = st.radio("Which forecasts are counted (origin basis)", list(BASES), format_func=BASES.get, key="cm_basis",
                     help="All origins: a forecast every 15 minutes, the basis of reports/FORECAST_DL.md. Day-ahead: "
                          "one forecast a day at 00:00, on days every model covers, as in the bill computation.")
    raw = data.load_stats(data.files_key(files), channel)
    if raw.empty:
        st.info("The prediction files contain no scored window.")
        _not_evaluated(base, files, [])
        return
    paired, unpaired = logic.pair_with_reference(raw)
    stats = paired if basis == "paired" else logic.midnight_common(raw)
    if basis == "paired" and unpaired:
        st.warning("Daily seasonal-naive predictions are missing for: " + ", ".join(unpaired) + ". Each model is "
                   "scored on its own windows there, so models are not strictly compared on the same days.")
    if split != "both":
        stats = stats[stats["split"] == split]
    available = logic.sort_models(stats["model"])
    months = sorted(stats["month"].unique())
    chosen_months = st.multiselect("Months", months, default=months, key=f"cm_months_{split}_{basis}",
                                   format_func=lambda m: pd.Period(m, freq="M").strftime("%b %Y"),
                                   help="All months by default. Remove some to see how the ranking changes.")
    f1, f2 = st.columns([2, 3])
    family_options = list(dict.fromkeys(logic.family_of(m) for m in available))
    families = f1.multiselect("Model families", family_options, default=family_options,
                              format_func=lambda f: logic.FAMILY_LABELS.get(f, f), key="cm_families",
                              help="Baseline rules, tree / classical ML, and three kinds of neural network.")
    pool = [m for m in available if logic.family_of(m) in families]
    models = f2.multiselect("Models", pool, default=pool, format_func=logic.display_name, key="cm_models",
                            help="The models to rank and chart.")
    view = stats[stats["model"].isin(models) & stats["month"].isin(chosen_months)]
    glossary.showing(SPLIT_CHOICES[split].lower(), f"{len(chosen_months)} of {len(months)} months",
                     metric_name(metric, channel), f"{len(models)} models",
                     "day-ahead 00:00 origins" if basis == "daily" else "all origins, paired")
    if view.empty:
        st.info("Nothing matches these choices. Select at least one month and one model.")
    else:
        overall = logic.aggregate_stats(view, "model")
        monthly = logic.aggregate_stats(view, ["model", "month"])
        order = overall.assign(bad=logic.badness(overall[metric], metric)).sort_values("bad")["model"].tolist()
        _ranking(overall, order, metric, channel)
        _bar(overall, order, metric, channel)
        _lines(monthly, order, metric, channel)
        _heatmap(monthly, order, metric, channel)
        _pairwise(monthly, order, metric, channel)
    _not_evaluated(base, files, list(raw["model"].unique()))
    _consistency(base, paired, unpaired, channel)


def _ranking(overall: pd.DataFrame, order: list, metric: str, channel: str) -> None:
    label, decimals, _ = logic.COMPARE_METRICS[metric]
    st.subheader(f"Ranking by {metric_name(metric, channel)}")
    ranked = overall.set_index("model").loc[order].reset_index()
    table = pd.DataFrame({
        "rank": range(1, len(ranked) + 1),
        "model": ranked["model"].map(logic.display_name),
        "family": ranked["model"].map(lambda m: logic.FAMILY_LABELS[logic.family_of(m)]),
        "value": ranked[metric].round(decimals),
        "windows": ranked["windows"],
    })
    col = glossary.column
    st.dataframe(table, hide_index=True, width="stretch", column_config={
        "rank": col("Rank", "1 is the best for the chosen metric."),
        "model": col("Model", "Name of the forecasting method."),
        "family": col("Model family", "Kind of method; baselines are the bar to beat."),
        "value": col(label, f"{_better(metric).capitalize()}. Computed over all selected forecasts together."),
        "windows": col("Forecasts counted", "Number of 24-hour forecasts behind the value."),
    })
    st.caption("Click a column header to sort.")


def _bar(overall: pd.DataFrame, order: list, metric: str, channel: str) -> None:
    values = overall.set_index("model")[metric]
    st.subheader(f"{metric_name(metric, channel)}, by model")
    fig = go.Figure()
    for family, label in logic.FAMILY_LABELS.items():
        members = [m for m in order if logic.family_of(m) == family]
        if members:
            fig.add_bar(x=[logic.display_name(m) for m in members], y=[values[m] for m in members], name=label,
                        marker=dict(color=logic.FAMILY_COLOURS[family]),
                        hovertemplate=f"%{{x}}: %{{y:.3f}}<extra>{label}</extra>")
    fig.update_layout(barmode="relative", xaxis_title="Model", yaxis_title=logic.COMPARE_METRICS[metric][0],
                      xaxis=dict(categoryorder="array", categoryarray=[logic.display_name(m) for m in order]))
    if metric == "peak_ratio":
        fig.add_hline(y=1.0, line=dict(color=style.REFERENCE, width=1.2, dash="dot"))
    style.show(style.finish(fig, 380, hover="closest"),
               f"Best model on the left; {_better(metric)}. Colour shows the model family.")


def _lines(monthly: pd.DataFrame, order: list, metric: str, channel: str) -> None:
    st.subheader(f"{metric_name(metric, channel)}, month by month")
    fig = go.Figure()
    seen = {}
    for model in order:
        part = monthly[monthly["model"] == model].sort_values("month")
        family = logic.family_of(model)
        seen[family] = seen.get(family, -1) + 1
        fig.add_trace(go.Scatter(x=part["month"], y=part[metric], mode="lines+markers", name=logic.display_name(model),
                                 line=dict(color=logic.model_colour(model), width=1.8, dash=logic.model_dash(model)),
                                 marker=dict(symbol=MARKERS[seen[family] % len(MARKERS)], size=7),
                                 hovertemplate=f"{logic.display_name(model)}: %{{y:.3f}}<extra></extra>"))
    fig.update_layout(xaxis_title="Month", yaxis_title=logic.COMPARE_METRICS[metric][0], xaxis_type="category")
    if metric == "peak_ratio":
        fig.add_hline(y=1.0, line=dict(color=style.REFERENCE, width=1.2, dash="dot"))
    style.show(style.finish(fig, 440),
               f"One line per model; {_better(metric)}. Lines of one family share a colour and differ by dash and "
               "marker. Click a legend entry to hide it. Sep 2024 – May 2025 are validation, Jun 2025 on are test.")


def _heatmap(monthly: pd.DataFrame, order: list, metric: str, channel: str) -> None:
    st.subheader(f"{metric_name(metric, channel)}: model by month")
    grid = monthly.pivot(index="model", columns="month", values=metric).reindex(order)
    direction = logic.COMPARE_METRICS[metric][2]
    scale = dict(colorscale="RdBu", zmid=1.0) if direction == "one" else \
        dict(colorscale="Blues", reversescale=direction == "high")
    # Plotly's "Blues" is dark at the low end, so it is reversed only when a high value is the good one.
    fig = go.Figure(go.Heatmap(z=grid.to_numpy(), x=list(grid.columns), y=[logic.display_name(m) for m in grid.index],
                               colorbar=dict(title=logic.COMPARE_METRICS[metric][0]), xgap=2, ygap=2,
                               hovertemplate="%{y}, %{x}: %{z:.3f}<extra></extra>", **scale))
    fig.update_layout(xaxis_title="Month", yaxis_title="Model", xaxis_type="category", yaxis_autorange="reversed")
    shade = "White is 1.0 (ideal); red is too low, blue too high." if direction == "one" else \
        "The deeper the blue, the better."
    style.show(style.finish(fig, 130 + 30 * len(grid), legend=False, hover="closest"),
               f"Each cell is one model in one month. {shade} A whole pale column is a month that was hard for "
               "everyone.")


def _pairwise(monthly: pd.DataFrame, order: list, metric: str, channel: str) -> None:
    st.subheader("Head to head: model A against model B")
    if len(order) < 2:
        st.info("Select at least two models to compare them month by month.")
        return
    other = logic.REFERENCE_MODEL if logic.REFERENCE_MODEL in order[1:] else order[1]
    c1, c2 = st.columns(2)
    a = c1.selectbox("Model A", order, index=0, format_func=logic.display_name, key="cm_a",
                     help="Starts as the best-ranked model.")
    b = c2.selectbox("Model B", order, index=order.index(other), format_func=logic.display_name, key="cm_b",
                     help="Starts as daily seasonal-naive (repeat yesterday), the simple rule to beat.")
    if a == b:
        st.info("Choose two different models.")
        return
    pairs = logic.pairwise(monthly, a, b, metric)
    if pairs.empty:
        st.info("These two models have no month in common.")
        return
    name_a, name_b = logic.display_name(a), logic.display_name(b)
    wins_a, wins_b = int((pairs["winner"] == a).sum()), int((pairs["winner"] == b).sum())
    m1, m2, m3 = st.columns(3)
    m1.metric(f"Months won by {name_a}", wins_a, help=f"Months where A is better ({_better(metric)}).")
    m2.metric(f"Months won by {name_b}", wins_b, help=f"Months where B is better ({_better(metric)}).")
    m3.metric("Ties", len(pairs) - wins_a - wins_b, help="Months where both give the same value.")
    fig = go.Figure()
    for model, name, pattern in ((a, name_a, ""), (b, name_b, "/")):
        won = pairs[pairs["winner"] == model]
        fig.add_bar(x=won["month"], y=won["difference"], name=f"{name} wins",
                    marker=dict(color=logic.model_colour(model), pattern_shape=pattern),
                    hovertemplate="%{x}: A − B = %{y:.3f}<extra></extra>")
    fig.update_layout(barmode="relative", xaxis_title="Month",
                      yaxis_title=f"A − B, {logic.COMPARE_METRICS[metric][0]}",
                      xaxis=dict(type="category", categoryorder="array", categoryarray=list(pairs["month"])))
    st.markdown(f"##### Monthly difference: {name_a} minus {name_b}")
    style.show(style.finish(fig, 340, hover="closest"),
               "Each bar is A's value minus B's in one month. Its colour and pattern (plain for A, hatched for B) "
               "show who did better; the longer the bar, the bigger the gap.")
    col = glossary.column
    st.dataframe(pairs.assign(winner=pairs["winner"].map(logic.display_name)), hide_index=True, width="stretch",
                 column_config={
                     "month": col("Month", "Calendar month of the forecast origin."),
                     "a": col(f"A: {name_a}", _better(metric).capitalize() + "."),
                     "b": col(f"B: {name_b}", _better(metric).capitalize() + "."),
                     "difference": col("A − B", "Difference of the two values."),
                     "winner": col("Better model", "Which of the two did better that month."),
                 })


def _not_evaluated(base, files, evaluated: list) -> None:
    bench = data.load_benchmark(base)
    failed = []
    if bench is not None and not bench.empty:
        prepared = logic.prepare_benchmark(bench)
        failed = sorted(prepared.loc[prepared["status"] == "exceeded 30-minute budget", "model"].unique())
    for model in failed:
        st.info(f"**{logic.display_name(model)}: {NOT_EVALUATED}.** It has no forecast, so it has no value here.")
    known = set(bench["model"]) if bench is not None and "model" in bench else set()
    excluded = [m for m in logic.sort_models(known | {m for m, _ in files}) if m not in evaluated and m not in failed]
    if excluded:
        st.caption("Excluded because they have no forecast file or no scored window: "
                   + ", ".join(logic.display_name(m) for m in excluded) + ".")


def _consistency(base, paired: pd.DataFrame, unpaired: list, channel: str) -> None:
    """Always computed on all months and the default basis, whatever is selected above."""
    st.subheader("Consistency check against reports/FORECAST_DL.md")
    text = data.report_text(base)
    if text is None:
        st.info("`reports/FORECAST_DL.md` was not found, so there is nothing to check against.")
        return
    usable = paired[~paired["split"].isin(unpaired)]
    if usable.empty:
        st.info("The check needs daily seasonal-naive predictions, which are not available here.")
        return
    result = logic.check_against_report(logic.aggregate_stats(usable, ["model", "split"]),
                                        logic.parse_report(text), channel)
    if result.empty:
        st.info("The report has no value for the models and split shown.")
        return
    bad = int((~result["matches"]).sum())
    if bad:
        st.error(f"❌ {bad} of {len(result)} values differ from the report (all months, all origins, {channel}).")
    else:
        st.success(f"✅ All {len(result)} values match the report within rounding (WAPE on {channel} and PDE_S; all "
                   "months, all origins, paired).")
    with st.expander("Values compared"):
        col = glossary.column
        st.dataframe(result.assign(model=result["model"].map(logic.display_name)), hide_index=True, width="stretch",
                     column_config={
                         "model": col("Model", "Name of the forecasting method."),
                         "split": col("Data period", "val = validation; test = descriptive only."),
                         "metric": col("Measure", "wape:<quantity> or pde_s."),
                         "dashboard": col("This page", "Recomputed from the prediction files.", "%.3f"),
                         "report": col("FORECAST_DL.md", "Value printed in the report.", "%.3f"),
                         "matches": col("Matches?", "Ticked when they agree to the report's 3 decimals."),
                     })
    st.caption("The report gives paired WAPE for both splits (_v2 and _peak models: validation only) and PDE_S for "
               "validation.")
