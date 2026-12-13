"""Page - Monthly view: one month of measured consumption against each model's day-ahead forecasts."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from smartgrid.billing.delta_facture import common_origins

from . import data, glossary, logic, overview, style

MEASURED = "Measured"
TREE, DEEP = ("classical ML",), ("recurrent", "convolutional", "attention")
RESOLUTIONS = {"15 min": "15-minute step", "Hourly": "hour", "Daily": "day"}
DAILY_CHOICES = {"kwh": "Daily total energy (kWh)", "peak": "Daily peak apparent power S_avg (kVA)"}
TOTALS = ("dEa", "dEr")  # energies add up over a period; powers are averaged


def month_label(month: str, split: str) -> str:
    return f"{pd.Period(month, freq='M').strftime('%b %Y')} ({'validation' if split == 'val' else 'test'})"


def render(base) -> None:
    st.header("Monthly view: one month, measured against the models")
    glossary.page_intro("Monthly view")
    st.markdown(glossary.SPLIT_NOTE)
    df = data.load_em_virtual(base)
    if df is None or df.empty:
        st.info("`data/processed/em_virtual.parquet` was not found: no consumption overview, and imputed data "
                "cannot be marked.")
        df = None
    else:
        st.subheader("Consumption month by month (kWh, peak kVA, power factor)")
        overview.chart(df)
        overview.table(df)
    files = data.prediction_files(base)
    if not files:
        st.info("No prediction files were found under `data/predictions/runs/`, so there is no month to compare.")
        return
    key = data.files_key(files)
    energy = data.load_day_ahead_windows(key, "dEa")  # which models and months exist does not depend on the target
    if not energy:
        st.info("The prediction files contain no scored 00:00 window.")
        return
    month_split = {}
    for (_, split), (origins, _) in energy.items():
        month_split.update(dict.fromkeys(origins.to_numpy().astype("datetime64[M]").astype(str), split))
    available = logic.sort_models({m for m, _ in energy})
    month, channel, chosen, resolution = _controls(base, month_split, available)
    split = month_split[month]
    windows = data.load_day_ahead_windows(key, channel)
    # the days every available model can forecast: the rule the bill computation uses
    common = common_origins(windows)[split]
    days = common[common.to_period("M") == pd.Period(month, freq="M")].sort_values()
    models = [m for m in chosen if m != MEASURED]
    series = {m: windows[(m, split)] for m in models if (m, split) in windows}
    missing = [logic.display_name(m) for m in models if (m, split) not in windows]
    if missing:
        st.info("No day-ahead forecast for this month's split, so not drawn: " + ", ".join(missing) + ".")
    glossary.showing(month_label(month, split), channel, f"one point per {RESOLUTIONS[resolution]}",
                     ", ".join([MEASURED] * (MEASURED in chosen) + [logic.display_name(m) for m in series]))
    measured = _measured(df, windows, split, month, channel)
    _forecast_chart(measured, series, month, channel, resolution, MEASURED in chosen)
    _daily_chart(df, windows, series, split, month, MEASURED in chosen)
    _model_table(series, days, month, channel)


def _controls(base, month_split: dict, available: list):
    bench = data.load_benchmark(base)
    defaults = [MEASURED]
    for m in (logic.best_of_families(bench, available, TREE), logic.best_of_families(bench, available, DEEP),
              logic.REFERENCE_MODEL if logic.REFERENCE_MODEL in available else None):
        if m:
            defaults.append(m)
    months = sorted(month_split)
    c1, c2 = st.columns(2)
    month = c1.selectbox("Month", months, index=len(months) - 1, format_func=lambda m: month_label(m, month_split[m]),
                         key="mv_month",
                         help="Every month that has forecasts, marked validation (used to compare models) or test "
                              "(descriptive only).")
    channel = c2.selectbox("Quantity (target)", list(glossary.CHANNELS), format_func=glossary.channel_title,
                           key="mv_target", help="What was forecast: an energy per 15 minutes or an average power.")
    c3, c4 = st.columns([3, 1])
    chosen = c3.multiselect("Curves to show", [MEASURED, *available], default=defaults, format_func=logic.display_name,
                            key="mv_models",
                            help="Defaults: measured data, the tree model and the deep model with the lowest "
                                 "validation error on dEa, and daily seasonal-naive (repeat yesterday).")
    resolution = c4.radio("Time covered by each point", list(RESOLUTIONS), index=1, key="mv_resolution",
                          help="15 min is the raw step. Hourly and daily add up energy and average power.")
    return month, channel, chosen, resolution


def _measured(df, windows, split: str, month: str, channel: str) -> pd.DataFrame:
    """Measured values on the month's 15-minute grid: the meter series if present, else the forecast files' truth."""
    grid = logic.month_grid(month)
    if df is not None:
        rows = df.set_index("timestamp").reindex(grid)
        return pd.DataFrame({"value": rows[channel], "dEa": rows["dEa"], "S_avg": rows["S_avg"],
                             "imputed": rows["is_imputed"].fillna(False).astype(bool)}, index=grid)
    out = pd.DataFrame(index=grid)
    for column, name in (("value", channel), ("dEa", "dEa"), ("S_avg", "S_avg")):
        pieces = [logic.day_ahead_series(o, a[f"true_{name}"]) for (_, s), (o, a) in windows.items() if s == split]
        joined = pd.concat(pieces) if pieces else pd.Series(dtype=float, index=pd.DatetimeIndex([]))
        out[column] = joined[~joined.index.duplicated()].reindex(grid)
    return out.assign(imputed=False)


def _forecast_chart(measured, series, month: str, channel: str, resolution: str, show_measured: bool) -> None:
    title, unit = glossary.CHANNELS[channel]
    total = channel in TOTALS
    if total:
        title = title.replace("15-minute step", RESOLUTIONS[resolution])
    st.subheader(f"{title} ({unit}): measured vs day-ahead forecasts")
    grid = measured.index
    mode = "lines+markers" if resolution == "Daily" else "lines"
    fig = go.Figure()
    values = logic.bin_series(measured["value"], resolution, total)
    for model, (origins, arrays) in series.items():
        line = logic.day_ahead_series(origins, arrays[f"pred_{channel}"]).reindex(grid)
        line = logic.bin_series(line, resolution, total)
        fig.add_trace(go.Scatter(x=line.index, y=line, name=logic.forecast_label(model), mode=mode,
                                 line=dict(color=logic.model_colour(model), width=1.5, dash=logic.model_dash(model)),
                                 hovertemplate=f"{logic.display_name(model)}: %{{y:,.1f}} {unit}<extra></extra>"))
    if show_measured:  # drawn last so it stays on top; legendrank keeps it first in the legend
        fig.add_trace(go.Scatter(x=values.index, y=values, name="Measured", mode=mode, legendrank=1,
                                 line=dict(color=style.MEASURED, width=2.6),
                                 hovertemplate=f"Measured: %{{y:,.1f}} {unit}<extra></extra>"))
    imputed = logic.bin_series(measured["imputed"].astype(float), resolution, total=True) > 0
    marked = values[imputed.reindex(values.index, fill_value=False)].dropna()
    if len(marked):
        fig.add_trace(go.Scatter(x=marked.index, y=marked, mode="markers", name="Includes imputed (gap-filled) data",
                                 marker=dict(color=style.IMPUTED, size=7, symbol="diamond"),
                                 hovertemplate=f"Includes imputed data: %{{y:,.1f}} {unit}<extra></extra>"))
    fig.update_layout(xaxis_title="Date and time (start of each period)", yaxis_title=f"{title} ({unit})")
    style.show(style.finish(fig, 440),
               "Each forecast line is built from one forecast per day, made at 00:00 for the next 24 hours. A break "
               "in a line means that model has no forecast for that day. Red diamonds are gap-filled readings. "
               "Drag across the chart to zoom.")


def _daily_chart(df, windows, series, split: str, month: str, show_measured: bool) -> None:
    what = st.radio("Daily figure", list(DAILY_CHOICES), format_func=DAILY_CHOICES.get, horizontal=True,
                    key="mv_daily", help="Total energy of each day, or the highest apparent power reached that day.")
    column, name, total = ("dEa", "dEa", True) if what == "kwh" else ("S_avg", "S_avg", False)
    unit = "kWh" if total else "kVA"
    st.subheader(f"{DAILY_CHOICES[what]}, day by day")
    measured = _measured(df, windows, split, month, name)

    def per_day(values: pd.Series) -> pd.Series:
        day = (values.index - logic.STEP).floor("D")
        grouped = values.groupby(day)
        return grouped.sum(min_count=1) if total else grouped.max()

    fig = go.Figure()
    if show_measured:
        day_values = per_day(measured[column])
        fig.add_trace(go.Scatter(x=day_values.index, y=day_values, name="Measured", mode="lines+markers",
                                 line=dict(color=style.MEASURED, width=2.4),
                                 hovertemplate=f"Measured: %{{y:,.1f}} {unit}<extra></extra>"))
    for model, (origins, arrays) in series.items():
        day_values = per_day(logic.day_ahead_series(origins, arrays[f"pred_{name}"]).reindex(measured.index))
        fig.add_trace(go.Scatter(x=day_values.index, y=day_values, name=logic.forecast_label(model),
                                 mode="lines+markers",
                                 line=dict(color=logic.model_colour(model), width=1.5, dash=logic.model_dash(model)),
                                 hovertemplate=f"{logic.display_name(model)}: %{{y:,.1f}} {unit}<extra></extra>"))
    fig.update_layout(xaxis_title="Day", yaxis_title=DAILY_CHOICES[what])
    style.show(style.finish(fig, 360),
               "One point per day. The closer a forecast follows the measured line, the better; missing points are "
               "days without a forecast.")


def model_month_table(series: dict, days: pd.DatetimeIndex, channel: str) -> pd.DataFrame:
    """One row per model on the given days: errors on the target, peaks on S_avg, month energy from dEa."""
    rows = []
    for model, (origins, arrays) in series.items():
        take = origins.get_indexer(days)
        take = take[take >= 0]
        if not len(take):
            continue
        stats = logic.window_stats(arrays[f"true_{channel}"][take], arrays[f"pred_{channel}"][take],
                                   arrays["true_S_avg"][take], arrays["pred_S_avg"][take])
        metrics = logic.aggregate_stats(stats.assign(model=model), "model").iloc[0]
        kwh, kwh_true = float(arrays["pred_dEa"][take].sum()), float(arrays["true_dEa"][take].sum())
        rows.append(dict(
            model=model, wape=metrics["wape"], mae=metrics["mae"], rmse=metrics["rmse"], pde_s=metrics["pde_s"],
            peak_ratio=metrics["peak_ratio"], kwh_forecast=kwh, kwh_measured=kwh_true,
            kwh_error_pct=100 * (kwh / kwh_true - 1) if kwh_true else float("nan"),
            max_s_forecast=float(arrays["pred_S_avg"][take].max()),
            max_s_measured=float(arrays["true_S_avg"][take].max()),
        ))
    return pd.DataFrame(rows)


def _model_table(series: dict, days: pd.DatetimeIndex, month: str, channel: str) -> None:
    st.subheader("How the models behaved this month")
    in_month = pd.Period(month, freq="M").days_in_month
    st.markdown(f"**Basis: day-ahead windows, origin 00:00.** {len(days)} of {in_month} days: those every available "
                "model can forecast, as in the bill computation, so all models are judged on the same days.")
    table = model_month_table(series, days, channel)
    if table.empty:
        st.info("Choose at least one model with a forecast for this month.")
        return
    table = table.sort_values("wape").reset_index(drop=True)
    best = table["wape"].idxmin()
    table.insert(0, "best", ["★ best" if i == best else "" for i in table.index])
    table["model"] = table["model"].map(logic.display_name)
    unit = glossary.CHANNELS[channel][1]
    col = glossary.column
    styled = table.style.apply(
        lambda row: ["background-color: rgba(15,163,177,0.28)" if row.name == best else ""] * len(row), axis=1)
    st.dataframe(styled, hide_index=True, width="stretch", column_config={
        "best": col("Best", "Lowest WAPE on the chosen quantity this month."),
        "model": col("Model", "Name of the forecasting method."),
        "wape": col("WAPE (%)", "Total error as a share of total measured value. Good: low.", "%.3f"),
        "mae": col(f"MAE ({unit})", "Average size of an error. Good: low.", "%.3f"),
        "rmse": col(f"RMSE ({unit})", "Like MAE but big misses count more. Good: low.", "%.3f"),
        "pde_s": col("PDE_S (%)", "Error on each day's peak apparent power. Good: low.", "%.3f"),
        "peak_ratio": col("Peak ratio", "Forecast peak ÷ measured peak of S_avg. Good: close to 1.0.", "%.3f"),
        "kwh_forecast": col("Energy forecast (kWh)", "Sum of forecast dEa over the days counted.", "%.0f"),
        "kwh_measured": col("Energy measured (kWh)", "Sum of measured dEa over the same days.", "%.0f"),
        "kwh_error_pct": col("Energy error (%)", "Forecast minus measured. Good: close to 0.", "%+.1f"),
        "max_s_forecast": col("Max S forecast (kVA)", "Highest forecast S_avg over the days counted.", "%.1f"),
        "max_s_measured": col("Max S measured (kVA)", "Highest measured S_avg over the same days.", "%.1f"),
    })
    st.caption("**Reading the table:** the highlighted row (★) has the lowest WAPE this month. A model can have the "
               "lowest average error and still miss the peaks, so check PDE_S and the peak ratio too. The kWh here "
               "cover only the days counted, so they can be lower than the month's total above.")
