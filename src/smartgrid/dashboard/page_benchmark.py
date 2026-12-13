"""Page 2 - Benchmark arena: metric table/chart and forecast-vs-actual overlay."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from . import data, glossary, logic, style

TABLE_COLS = ["model_label", "family", "split", "channel", "run", "status", "wape_pct", "mae", "rmse", "r2",
              "pde_p_pct", "pde_s_pct", "n_parameters", "fit_seconds"]

# metric label in logic.METRICS -> (plain title, axis name, unit or None for "unit of the quantity", hover format,
# how to read)
METRIC_TEXT = {
    "WAPE (%)": ("Forecast error, WAPE", "WAPE", "%", ",.2f", "Lower bars are better: total error as a share of "
                 "total consumption."),
    "MAE": ("Average forecast error, MAE", "MAE", None, ",.3f", "Lower bars are better: the typical size of one error."),
    "RMSE": ("Forecast error with large misses weighted up, RMSE", "RMSE", None, ",.3f",
             "Lower bars are better; a model that makes a few big misses scores worse here."),
    "R²": ("Share of variation explained, R²", "R²", "", ".3f", "Higher bars are better; 1 would be a perfect "
           "forecast."),
    "PDE-P (%)": ("Peak demand error on active power, PDE-P", "PDE-P", "%", ",.2f",
                  "Lower bars are better: how far the forecast daily peak is from the measured one."),
    "PDE-S (%)": ("Peak demand error on apparent power, PDE-S", "PDE-S", "%", ",.2f",
                  "Lower bars are better: how far the forecast daily peak is from the measured one."),
    "Parameters": ("Model size, number of trained parameters", "Parameters", "", ",.0f",
                   "Taller bars are more complex models; baselines have none."),
    "Fit time (s)": ("Training (fit) time", "Fit time", "s", ",.1f", "Lower bars are cheaper to train."),
    "Predict time (s)": ("Prediction time", "Predict time", "s", ",.2f", "Lower bars produce forecasts faster."),
}
CHANNEL_UNITS = {c: unit for c, (_, unit) in glossary.CHANNELS.items()}


def render(base) -> None:
    st.header("Benchmark arena: which model forecasts best?")
    glossary.page_intro("Benchmark arena")
    st.markdown(glossary.SPLIT_NOTE)
    glossary.model_inputs()
    raw = data.load_benchmark(base)
    files = data.prediction_files(base)
    if raw is None or raw.empty:
        st.info("`reports/benchmark.csv` was not found or is empty, so there are no benchmark rows to compare.")
    else:
        prepared = logic.prepare_benchmark(raw)
        if ((prepared["model"] == "SVR") & (prepared["status"] == "exceeded 30-minute budget")).any():
            st.info(glossary.SVR_NOTE + " It is left out of the charts rather than drawn as zero.")
        _table_and_chart(prepared)
    st.subheader("Peak ratio: are the daily peaks predicted high enough?")
    _peak_shrinkage(files, raw)
    st.subheader("Forecast vs measured, 24 hours ahead")
    _overlay(base, raw, files)


def _family_colour_map() -> dict:
    return {logic.FAMILY_LABELS[f]: c for f, c in logic.FAMILY_COLOURS.items()}


def _clean_facet_titles(fig) -> None:
    fig.for_each_annotation(lambda a: a.update(text=a.text.split("=")[-1]))


def _table_and_chart(bench: pd.DataFrame) -> None:
    runs = sorted(bench["run"].unique())
    c1, c2, c3, c4 = st.columns(4)
    splits = c1.multiselect("Data period (split)", sorted(bench["split"].unique()),
                            default=sorted(bench["split"].unique()), format_func=glossary.split_name,
                            help="Validation is used to compare models. Test is descriptive only.")
    channels = c2.multiselect("Quantity forecast", list(bench["channel"].unique()),
                              default=["dEa"] if "dEa" in set(bench["channel"]) else None,
                              format_func=glossary.channel_title,
                              help="dEa and dEr are energies per 15 minutes; P_avg and S_avg are average powers.")
    families = c3.multiselect("Model family", sorted(bench["family"].unique()),
                              default=sorted(bench["family"].unique()),
                              format_func=lambda f: logic.FAMILY_LABELS.get(f, f),
                              help="Each family has its own colour on every page.")
    chosen_runs = c4.multiselect("Training run", runs, default=runs,
                                 help="A run is one batch of models trained and scored together, named by its date "
                                      "and time.")
    metric_label = st.selectbox("Measure to compare", list(logic.METRICS), index=0,
                                format_func=lambda m: METRIC_TEXT[m][0],
                                help="Accuracy measures (WAPE, MAE, RMSE, R², PDE) or cost measures (size and time).")
    metric = logic.METRICS[metric_label]
    title, axis, unit, number_format, how = METRIC_TEXT[metric_label]
    view = bench[bench["split"].isin(splits) & bench["channel"].isin(channels)
                 & bench["family"].isin(families) & bench["run"].isin(chosen_runs)]
    if view.empty:
        st.info("No benchmark rows match these filters.")
        return
    view = view.copy()
    dup = view.duplicated(["model", "split", "channel"], keep=False)
    view["label"] = [f"{m} ({r[:8]})" if d else m for m, r, d in zip(view["model_label"], view["run"], dup)]
    plotted = view[view["status"].eq("ok") & view[metric].notna()]
    failed = view[view["status"].ne("ok")].drop_duplicates(["model", "split"])
    shown_channels = [c for c in channels if c in set(view["channel"])]
    one_unit = CHANNEL_UNITS.get(shown_channels[0], "") if len(shown_channels) == 1 else "unit of each quantity"
    axis_unit = one_unit if unit is None else unit
    axis_title = f"{axis} ({axis_unit})" if axis_unit else f"{axis} (no unit)" if axis == "R²" else f"{axis} (count)"
    st.subheader(f"{title} ({axis_unit}), by model" if axis_unit else f"{title}, by model")
    glossary.showing(" and ".join(glossary.split_name(s).lower() for s in sorted(splits, reverse=True)) + " data",
                     ", ".join(shown_channels), metric_label, f"{view['model'].nunique()} models")
    if plotted.empty:
        st.info(f"No row has a value for {metric_label} under these filters.")
    else:
        order = logic.sort_models(plotted["model"])
        label_order = list(dict.fromkeys(plotted.sort_values("model", key=lambda s: s.map(order.index))["label"]))
        st.caption("Longer training = the same network trained with more windows and a learning-rate schedule; "
                   "peak-aware loss = the same network trained to care more about the highest-demand windows.")
        chart = plotted.assign(
            family_name=plotted["family"].map(lambda f: logic.FAMILY_LABELS.get(f, f)),
            split_name=plotted["split"].map(glossary.split_name),
            hover_unit=plotted["channel"].map(CHANNEL_UNITS).fillna("") if unit is None else unit,
        )
        n_rows = chart["split"].nunique()
        fig = px.bar(chart, x="label", y=metric, color="family_name",
                     facet_row="split_name" if n_rows > 1 else None,
                     facet_col="channel" if chart["channel"].nunique() > 1 else None,
                     category_orders={"label": label_order,
                                      "split_name": [glossary.split_name(s) for s in ("val", "test")],
                                      "family_name": list(logic.FAMILY_LABELS.values())},
                     color_discrete_map=_family_colour_map(), custom_data=["hover_unit", "split_name", "channel"],
                     labels={"label": "Model", metric: axis_title, "channel": "Quantity"})
        fig.update_traces(hovertemplate="<b>%{x}</b><br>%{customdata[1]}, %{customdata[2]}<br>"
                                        f"{axis}: %{{y:{number_format}}} %{{customdata[0]}}<extra></extra>")
        fig.update_layout(bargap=0.3)
        if unit is None:  # different quantities have different units, so they cannot share a scale
            fig.update_yaxes(matches=None, showticklabels=True)
        _clean_facet_titles(fig)
        style.show(style.finish(fig, 330 * n_rows + 110, hover="closest"),
                   f"{how} Colour shows the model family.")
    for _, r in failed.iterrows():
        st.warning(f"**{r['model_label']}** ({r['split']}): {r['status']}, no forecast. "
                   f"It is left out of the chart rather than drawn as zero"
                   + (f" (the fit was stopped at {r['fit_seconds']:,.0f} s)." if pd.notna(r["fit_seconds"]) else "."))
    table = view[[c for c in TABLE_COLS if c in view.columns]].rename(columns={"model_label": "model"})
    table["family"] = table["family"].map(lambda f: logic.FAMILY_LABELS.get(f, f))
    st.markdown("**All measures for the selected rows** (hover a column name for its meaning)")
    error_unit = CHANNEL_UNITS.get(shown_channels[0], "") if len(shown_channels) == 1 else "unit of the quantity"
    st.dataframe(table, width="stretch", hide_index=True, column_config=_table_columns(error_unit))


def _table_columns(error_unit: str) -> dict:
    col = glossary.column
    return {
        "model": col("Model", "Name of the forecasting method."),
        "family": col("Model family", "Kind of method; baselines are the bar to beat."),
        "split": col("Data period", "val = validation (used to compare); test = descriptive only."),
        "channel": col("Quantity", "What was forecast: dEa (kWh), dEr (kvarh), P_avg (kW) or S_avg (kVA)."),
        "run": col("Training run", "Date and time (UTC) of the batch this row came from."),
        "status": col("Status", "'ok' means the model produced forecasts. Otherwise the reason it did not."),
        "wape_pct": col("WAPE (%)", "Total error as a share of total measured value. Good: low, near 0."),
        "mae": col(f"MAE ({error_unit})", "Average size of an error. Good: low."),
        "rmse": col(f"RMSE ({error_unit})", "Like MAE but big misses count more. Good: low, close to MAE."),
        "r2": col("R² (no unit)", "Share of variation explained. Good: close to 1."),
        "pde_p_pct": col("Peak error, active power (%)", "Error on the daily peak of P_avg (PDE-P). Good: low."),
        "pde_s_pct": col("Peak error, apparent power (%)", "Error on the daily peak of S_avg (PDE-S). Good: low."),
        "n_parameters": col("Parameters (count)", "Values the model learned. Fewer is simpler; baselines have 0."),
        "fit_seconds": col("Fit time (s)", "Time needed to train. Good: short."),
    }


def _overlay(base, raw, files) -> None:
    bench_models = set(raw["model"]) if raw is not None and "model" in raw else set()
    models = logic.sort_models(bench_models | {m for m, _ in files})
    if not models:
        st.info("No model or prediction file is available yet.")
        return
    status = {}
    if raw is not None and not raw.empty:
        prepared = logic.prepare_benchmark(raw)
        status = prepared.groupby("model")["status"].agg(lambda s: next((x for x in s if x != "ok"), "ok")).to_dict()
    c1, c2, c3 = st.columns([3, 1.5, 1.5])
    chosen = c1.multiselect("Models to draw", models, default=[m for m in models if (m, "val") in files][:1],
                            format_func=logic.display_name,
                            help="Each model is drawn in its family colour; line style separates models of one family.")
    split = c2.selectbox("Period to look at", ["val", "test"], format_func=glossary.SPLIT_OPTIONS.get,
                         help="Validation is used to compare models. Test is descriptive only.")
    channel = c3.selectbox("Quantity to draw", ["dEa", "dEr", "P_avg", "S_avg"], format_func=glossary.channel_title,
                           help="The quantity forecast over the next 24 hours.")
    usable = []
    for m in chosen:
        if status.get(m, "ok") != "ok":
            st.warning(f"**{logic.display_name(m)}**: {status[m]}, no forecast to draw.")
        elif (m, split) not in files:
            st.info(f"**{logic.display_name(m)}** has no exported predictions for `{split}` yet (for example a "
                    "deep-learning run whose parquet files have not been written).")
        else:
            usable.append(m)
    if not usable:
        return
    ref = data.load_origins(str(files[(usable[0], split)]), files[(usable[0], split)].stat().st_mtime)
    scored = ref[ref["is_scored"]]
    if scored.empty:
        st.info("No scored window in this file.")
        return
    days = sorted(scored["origin_timestamp"].dt.date.unique())
    d1, d2 = st.columns(2)
    day = d1.select_slider("Day the forecast is made", options=days, value=days[len(days) // 2],
                           help="Slide to pick which day's forecast to look at.")
    times = scored[scored["origin_timestamp"].dt.date == day]["origin_timestamp"]
    origin = d2.selectbox("Time the forecast is made", list(times), format_func=lambda t: t.strftime("%H:%M"),
                          help="Time of the last reading the model saw. The forecast covers the 24 hours after it.")
    glossary.showing(f"{glossary.split_name(split).lower()} split", channel,
                     f"forecast made {pd.Timestamp(origin):%d %b %Y %H:%M}",
                     ", ".join(logic.display_name(m) for m in usable))
    unit = CHANNEL_UNITS[channel]
    fig, truth_done = go.Figure(), False
    for m in usable:
        p = files[(m, split)]
        w = data.load_window(str(p), p.stat().st_mtime, pd.Timestamp(origin), channel)
        if w is None or not w["scored"]:
            st.info(f"**{logic.display_name(m)}**: this window was not scored (missing or non-finite values).")
            continue
        if not truth_done:
            fig.add_trace(go.Scatter(x=w["time"], y=w["true"], name="Measured", mode="lines",
                                     line=dict(color=style.MEASURED, width=2.8),
                                     hovertemplate=f"Measured: %{{y:,.1f}} {unit}<extra></extra>"))
            truth_done = True
        fig.add_trace(go.Scatter(x=w["time"], y=w["pred"], name=logic.forecast_label(m), mode="lines",
                                 line=dict(color=logic.model_colour(m), width=2, dash=logic.model_dash(m)),
                                 hovertemplate=f"{logic.display_name(m)}: %{{y:,.1f}} {unit}<extra></extra>"))
    if truth_done:
        st.markdown(f"##### {glossary.channel_title(channel)}: forecast vs measured")
        fig.update_layout(xaxis_title="Date and time", yaxis_title=glossary.channel_title(channel))
        style.show(style.finish(fig, 400),
                   "The thick line is what really happened; the closer a coloured line follows it, the better. "
                   "The 96 forecast steps cover the 24 hours after the forecast is made.")


def _peak_shrinkage(files, raw) -> None:
    """Mean of the max predicted S over the mean of the max true S, per model, from the exported predictions."""
    st.markdown("**1.0 means peaks are predicted correctly; below 1.0 means peaks are underestimated.**")
    if not files:
        st.info("No prediction files were found, so peak shrinkage cannot be computed.")
        return
    key = tuple((m, s, str(p), p.stat().st_mtime) for (m, s), p in sorted(files.items()))
    maxima = data.s_window_maxima(key)
    table = logic.peak_shrinkage(maxima)
    if table.empty:
        st.info("None of the prediction files has a scored window, so peak shrinkage cannot be computed.")
        return
    table = table.assign(label=table["model"].map(logic.display_name), family=table["model"].map(logic.family_of))
    order = [logic.display_name(m) for m in logic.sort_models(table["model"])]
    glossary.showing("S_avg (apparent power)", "every model with exported predictions",
                     "validation and test shown separately")
    chart = table.assign(family_name=table["family"].map(lambda f: logic.FAMILY_LABELS.get(f, f)),
                         split_name=table["split"].map(glossary.split_name))
    n_rows = chart["split"].nunique()
    fig = px.bar(chart, x="label", y="ratio", color="family_name",
                 facet_row="split_name" if n_rows > 1 else None,
                 category_orders={"label": order, "split_name": [glossary.split_name(s) for s in ("val", "test")],
                                  "family_name": list(logic.FAMILY_LABELS.values())},
                 color_discrete_map=_family_colour_map(), custom_data=["split_name"],
                 labels={"label": "Model", "ratio": "Peak ratio (no unit)"})
    fig.update_traces(hovertemplate="<b>%{x}</b><br>%{customdata[0]}<br>Peak ratio: %{y:.3f} (no unit)<extra></extra>")
    fig.add_hline(y=1.0, line=dict(color=style.REFERENCE, width=1.2, dash="dot"))
    fig.update_layout(bargap=0.3)
    fig.update_yaxes(range=[0, max(1.1, float(table["ratio"].max()) * 1.05)])
    _clean_facet_titles(fig)
    style.show(style.finish(fig, 300 * n_rows + 110, hover="closest"),
               "A bar reaching the dotted line (1.0) predicts peaks at the right height. A shorter bar means the "
               "model plays safe and underestimates them.")
    wide = table.pivot_table(index=["label", "family"], columns="split", values="ratio", aggfunc="first")
    wide = wide.reindex([i for lab in order for i in wide.index if i[0] == lab]).reset_index()
    wide = wide.rename(columns={"label": "model"}).round(3)
    wide["family"] = wide["family"].map(lambda f: logic.FAMILY_LABELS.get(f, f))
    st.dataframe(wide, hide_index=True, width="stretch", column_config={
        "model": glossary.column("Model", "Name of the forecasting method."),
        "family": glossary.column("Model family", "Kind of method."),
        "val": glossary.column("Peak ratio, validation", "Forecast peak ÷ measured peak. Good: close to 1.0."),
        "test": glossary.column("Peak ratio, test (descriptive)", "Same ratio on test data. Good: close to 1.0."),
    })
    missing = sorted({m for m in (raw["model"].unique() if raw is not None and "model" in raw else [])}
                     - {m for m, _ in maxima})
    if missing:
        st.caption("No result (no scored forecast): " + ", ".join(logic.display_name(m) for m in missing) + ".")
    st.caption("Computed on the windows each model scored that SeasonalNaiveDaily also scored, so models are "
               "compared on the same days.")
