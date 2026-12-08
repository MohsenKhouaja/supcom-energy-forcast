"""Page 2 - Benchmark arena: metric table/chart and forecast-vs-actual overlay."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from . import data, logic
from .style import finish

TABLE_COLS = ["model", "family", "split", "channel", "run", "status", "wape_pct", "mae", "rmse", "r2",
              "pde_p_pct", "pde_s_pct", "n_parameters", "fit_seconds"]


def render(base) -> None:
    st.header("Benchmark arena")
    raw = data.load_benchmark(base)
    files = data.prediction_files(base)
    if raw is None or raw.empty:
        st.info("`reports/benchmark.csv` was not found or is empty, so there are no benchmark rows to compare.")
    else:
        _table_and_chart(logic.prepare_benchmark(raw))
    st.subheader("Forecast vs actual")
    _overlay(base, raw, files)


def _table_and_chart(bench: pd.DataFrame) -> None:
    runs = sorted(bench["run"].unique())
    c1, c2, c3, c4 = st.columns(4)
    splits = c1.multiselect("Split", sorted(bench["split"].unique()), default=sorted(bench["split"].unique()))
    channels = c2.multiselect("Channel", list(bench["channel"].unique()), default=["dEa"] if "dEa" in set(bench["channel"]) else None)
    families = c3.multiselect("Model family", sorted(bench["family"].unique()), default=sorted(bench["family"].unique()))
    chosen_runs = c4.multiselect("Run", runs, default=runs, help="A run is one comparison cohort.")
    metric_label = st.selectbox("Metric", list(logic.METRICS), index=0)
    metric = logic.METRICS[metric_label]
    view = bench[bench["split"].isin(splits) & bench["channel"].isin(channels)
                 & bench["family"].isin(families) & bench["run"].isin(chosen_runs)]
    if view.empty:
        st.info("No benchmark rows match these filters.")
        return
    view = view.copy()
    dup = view.duplicated(["model", "split", "channel"], keep=False)
    view["label"] = [f"{m} ({r[:8]})" if d else m for m, r, d in zip(view["model"], view["run"], dup)]
    plotted = view[view["status"].eq("ok") & view[metric].notna()]
    failed = view[view["status"].ne("ok")].drop_duplicates(["model", "split"])
    if plotted.empty:
        st.info(f"No row has a value for {metric_label} under these filters.")
    else:
        order = logic.sort_models(plotted["model"])
        label_order = list(dict.fromkeys(plotted.sort_values("model", key=lambda s: s.map(order.index))["label"]))
        fig = px.bar(plotted, x="label", y=metric, color="split", barmode="group",
                     facet_col="channel" if plotted["channel"].nunique() > 1 else None,
                     category_orders={"label": label_order}, color_discrete_map=logic.SPLIT_COLOURS,
                     labels={"label": "", metric: metric_label})
        fig.update_traces(marker_line_color="white", marker_line_width=2)
        fig.update_layout(bargap=0.3)
        fig.for_each_annotation(lambda a: a.update(text=a.text.split("=")[-1]))
        st.plotly_chart(finish(fig, 380), width="stretch")
    for _, r in failed.iterrows():
        st.warning(f"**{r['model']}** ({r['split']}): {r['status']}. No forecast metrics exist, "
                   f"so it is left out of the chart rather than drawn as zero"
                   + (f" (the fit was stopped at {r['fit_seconds']:,.0f} s)." if pd.notna(r["fit_seconds"]) else "."))
    if "dEr" in set(view["channel"]) and metric == "mape_pct":
        st.caption("dEr MAPE is unreliable near zero; prefer WAPE.")
    table = view[[c for c in TABLE_COLS if c in view.columns]]
    st.dataframe(table, width="stretch", hide_index=True,
                 column_config={"status": st.column_config.TextColumn("status", help="'ok' means metrics exist.")})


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
    c1, c2, c3 = st.columns([3, 1, 1])
    chosen = c1.multiselect("Model(s)", models, default=[m for m in models if (m, "val") in files][:1])
    split = c2.selectbox("Split", ["val", "test"])
    channel = c3.selectbox("Channel", ["dEa", "dEr", "P_avg", "S_avg"])
    usable = []
    for m in chosen:
        if status.get(m, "ok") != "ok":
            st.warning(f"**{m}**: {status[m]}. There is no forecast to draw.")
        elif (m, split) not in files:
            st.info(f"**{m}** has no exported predictions for `{split}` yet (for example a deep-learning run whose "
                    "parquet files have not been written).")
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
    day = d1.select_slider("Origin day", options=days, value=days[len(days) // 2])
    times = scored[scored["origin_timestamp"].dt.date == day]["origin_timestamp"]
    origin = d2.selectbox("Origin time (last input reading)", list(times), format_func=lambda t: t.strftime("%H:%M"))
    fig, truth_done = go.Figure(), False
    for m in usable:
        p = files[(m, split)]
        w = data.load_window(str(p), p.stat().st_mtime, pd.Timestamp(origin), channel)
        if w is None or not w["scored"]:
            st.info(f"**{m}**: this window was not scored (missing or non-finite values).")
            continue
        if not truth_done:
            fig.add_trace(go.Scatter(x=w["time"], y=w["true"], name="Actual", mode="lines",
                                     line=dict(color=logic.INK, width=2.5)))
            truth_done = True
        fig.add_trace(go.Scatter(x=w["time"], y=w["pred"], name=m, mode="lines",
                                 line=dict(color=logic.model_colour(m), width=2, dash="solid")))
    if truth_done:
        fig.update_layout(yaxis_title=channel)
        st.plotly_chart(finish(fig, 380), width="stretch")
        st.caption("The 96 forecast steps cover the 24 hours after the origin reading.")
