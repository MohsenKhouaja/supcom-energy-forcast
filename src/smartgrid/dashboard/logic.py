"""Pure transformations behind the pages (no Streamlit import, no file access)."""

from __future__ import annotations

import math
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

FALLBACK_SUBSCRIBED_KVA = 600.0
NEAR_LIMIT_SHARE = 0.90
PF_THRESHOLD = 0.90
MIN_COVERAGE = 0.95
FIT_BUDGET_SECONDS = 1800.0

BASE_ORDER = [
    "Persistence", "SeasonalNaiveDaily", "SeasonalNaiveWeekly", "RandomForest", "XGBoost", "SVR",
    "GRU", "TCN", "Transformer",
]
# A variant is a retrained deep model: it keeps its base model's colour (and family) and differs in line style.
VARIANTS = {"_v2": "longer training", "_peak": "peak-aware loss"}
VARIANT_DASH = {"": "solid", "_v2": "dash", "_peak": "dot"}
MODEL_ORDER = [m + v for m in BASE_ORDER for v in ("", *VARIANTS) if v == "" or m in ("GRU", "TCN", "Transformer")]
FAMILIES = {
    "Persistence": "baseline", "SeasonalNaiveDaily": "baseline", "SeasonalNaiveWeekly": "baseline",
    "RandomForest": "classical ML", "XGBoost": "classical ML", "SVR": "classical ML",
    "GRU": "recurrent", "LSTM": "recurrent", "TCN": "convolutional", "Transformer": "attention",
}
REFERENCE_MODEL = "SeasonalNaiveDaily"

# One colour per model family on every page. Models of the same family differ by name and line style.
FAMILY_COLOURS = {
    "baseline": "#8c8c8c", "classical ML": "#008300", "recurrent": "#3987e5",
    "convolutional": "#c98500", "attention": "#d55181", "other": "#7f6ad8",
}
FAMILY_LABELS = {
    "baseline": "Baseline", "classical ML": "Tree / classical ML", "recurrent": "Recurrent network",
    "convolutional": "Convolutional network", "attention": "Attention network", "other": "Other model",
}
MEMBER_DASH = {"SeasonalNaiveDaily": "dash", "SeasonalNaiveWeekly": "dot", "XGBoost": "dash", "SVR": "dot"}

METRICS = {
    "WAPE (%)": "wape_pct", "MAE": "mae", "RMSE": "rmse", "R²": "r2",
    "PDE-P (%)": "pde_p_pct", "PDE-S (%)": "pde_s_pct",
    "Parameters": "n_parameters", "Fit time (s)": "fit_seconds", "Predict time (s)": "predict_seconds",
}


def split_variant(model: str):
    """'GRU_v2' -> ('GRU', '_v2'); a name without a known variant suffix is its own base."""
    for suffix in VARIANTS:
        if model.endswith(suffix) and len(model) > len(suffix):
            return model[: -len(suffix)], suffix
    return model, ""


def model_colour(model: str) -> str:
    return FAMILY_COLOURS[family_of(model)]


def model_dash(model: str) -> str:
    base, suffix = split_variant(model)
    return VARIANT_DASH[suffix] if suffix else MEMBER_DASH.get(base, "solid")


def family_of(model: str) -> str:
    return FAMILIES.get(split_variant(model)[0], "other")


def display_name(model: str) -> str:
    """Plain-words label: 'GRU_v2' -> 'GRU (longer training)'."""
    base, suffix = split_variant(model)
    return f"{base} ({VARIANTS[suffix]})" if suffix else model


def forecast_label(model: str) -> str:
    """Legend wording: 'GRU' -> 'Forecast: GRU, recurrent network'."""
    family = FAMILY_LABELS[family_of(model)]
    phrase = family if family.startswith("Tree") else family.lower()
    return f"Forecast: {display_name(model)}, {phrase}"


def sort_models(models) -> List[str]:
    present = set(models.unique() if isinstance(models, pd.Series) else models)  # a column can be very long
    known = [m for m in MODEL_ORDER if m in present]
    return known + sorted(present - set(known))


# ---- history ---------------------------------------------------------------------------------

FREQ = {"15 min": "15min", "Hourly": "1h", "Daily": "1D"}


def resample(df: pd.DataFrame, freq: str) -> pd.DataFrame:
    """dEa and dEr are summed (kWh, kvarh per bin); P_avg and S_avg are averaged; imputed_rows counts imputed 15-min rows."""
    g = df.set_index("timestamp").resample(FREQ[freq])
    out = pd.DataFrame({
        "dEa": g["dEa"].sum(min_count=1),
        "dEr": g["dEr"].sum(min_count=1),
        "P_avg": g["P_avg"].mean(),
        "S_avg": g["S_avg"].mean(),
        "imputed_rows": g["is_imputed"].sum(),
    })
    return out.dropna(how="all", subset=["dEa", "P_avg", "S_avg"])


def monthly_kwh(df: pd.DataFrame) -> pd.DataFrame:
    month = df["timestamp"].dt.to_period("M").astype(str)
    observed = df["dEa"].where(~df["is_imputed"]).groupby(month).sum()
    imputed = df["dEa"].where(df["is_imputed"]).groupby(month).sum()
    return pd.DataFrame({"observed_kwh": observed, "imputed_kwh": imputed}).reset_index(names="month")


# ---- benchmark -------------------------------------------------------------------------------

def benchmark_status(n_scored, fit_seconds) -> str:
    """'ok', or why a row has no metrics. A model with no scored window is never shown as a zero."""
    if pd.isna(n_scored) or n_scored > 0:
        return "ok"
    if pd.notna(fit_seconds) and fit_seconds >= FIT_BUDGET_SECONDS:
        return "exceeded 30-minute budget"
    return "no scored windows"


def prepare_benchmark(raw: pd.DataFrame) -> pd.DataFrame:
    df = raw.copy()
    df["family"] = df["model"].map(family_of)
    df["model_label"] = df["model"].map(display_name)
    df["status"] = [benchmark_status(n, f) for n, f in zip(df["n_scored_windows"], df["fit_seconds"])]
    bad = df["status"] != "ok"
    metric_cols = [c for c in METRICS.values() if c in df.columns and c != "fit_seconds"]
    df.loc[bad, metric_cols] = np.nan  # parameters/time of a failed fit say nothing about a forecast
    df["run"] = df["run_id"].str.slice(0, 15)
    return df


# ---- financial -------------------------------------------------------------------------------

LEDGER_ORDER = [
    ("energy", "Energy"), ("pf_adjustment", "Power-factor bonus (−) / penalty (+)"),
    ("power_premium", "Power premium"), ("tva_consumption", "TVA on consumption"),
    ("tva_redevance", "TVA on premium"), ("rtt", "RTT contribution"), ("surtaxe", "Municipal surtaxe"),
]


def ledger(bill) -> Dict[str, float]:
    """Engine bill -> {line label: TND} in display order, ending with the net."""
    out = {label: float(bill.amount(code)) for code, label in LEDGER_ORDER}
    out["Net"] = float(bill.total)
    return out


def month_ledgers(row: pd.Series, tariff=None):
    """Actual and predicted ledgers for one ΔFacture row, recomputed by the billing engine."""
    from smartgrid.billing import compute_bill

    kw = dict(tariff=tariff)
    actual = compute_bill(kwh=row["actual_kwh"], kvarh=row["actual_kvarh"], max_s_kva=row["actual_max_s_kva"], **kw)
    pred = compute_bill(kwh=row["pred_kwh"], kvarh=row["pred_kvarh"], max_s_kva=row["pred_max_s_kva"], **kw)
    return actual, pred


def with_coverage(delta: pd.DataFrame) -> pd.DataFrame:
    """Coverage recomputed from the day counts; `under_95` flags months below the 95 % threshold."""
    df = delta.copy()
    df["coverage_pct"] = 100 * df["days_covered"] / df["days_in_month"]
    df["under_95"] = df["coverage_pct"] < 100 * MIN_COVERAGE
    return df


# ---- alerts ----------------------------------------------------------------------------------

def cos_phi_of(kwh: float, kvarh: float) -> float:
    s = math.hypot(kwh, kvarh)
    return 1.0 if s == 0 else abs(kwh) / s


def cos_phi_table(df: pd.DataFrame, period: str) -> pd.DataFrame:
    """cos φ per month ('M') or day ('D') from ΣdEa and ΣdEr over non-imputed rows only."""
    real = df[~df["is_imputed"]]
    key = real["timestamp"].dt.to_period(period)
    g = real.groupby(key).agg(kwh=("dEa", "sum"), kvarh=("dEr", "sum"), rows=("dEa", "count"))
    g["cos_phi"] = [cos_phi_of(a, r) for a, r in zip(g["kwh"], g["kvarh"])]
    g["below_threshold"] = g["cos_phi"] < PF_THRESHOLD
    g.index = g.index.astype(str)
    return g.rename_axis("period").reset_index()


def forecast_s_alerts(peaks: pd.DataFrame, subscribed: float) -> pd.DataFrame:
    """Per model/split: scored windows whose forecast S exceeds the subscription or 90 % of it."""
    rows = []
    near = NEAR_LIMIT_SHARE * subscribed
    for _, r in peaks.iterrows():
        w = r["window_max"]
        over, close = int((w > subscribed).sum()), int(((w > near) & (w <= subscribed)).sum())
        level = "above subscription" if over else "above 90 % of subscription" if close else "ok"
        rows.append(dict(
            model=r["model"], split=r["split"], scored_windows=r["scored_windows"],
            peak_forecast_s_kva=r["peak_forecast_s"], peak_actual_s_kva=r["peak_actual_s"],
            headroom_kva=subscribed - r["peak_forecast_s"], windows_above_subscription=over,
            windows_90_to_100_pct=close, level=level,
        ))
    return pd.DataFrame(rows)


def imputed_days(df: pd.DataFrame) -> pd.DataFrame:
    day = df["timestamp"].dt.floor("D")
    g = df.groupby(day)["is_imputed"].agg(imputed_rows="sum", rows="count")
    g = g[g["imputed_rows"] > 0].copy()
    g["share_pct"] = 100 * g["imputed_rows"] / g["rows"]
    return g.rename_axis("day").reset_index()


# ---- peak shrinkage -------------------------------------------------------------------------

def peak_shrinkage(maxima: Dict, reference: str = REFERENCE_MODEL) -> pd.DataFrame:
    """Per (model, split): mean(max predicted S) / mean(max true S) over the windows the model scored.

    `maxima[(model, split)]` is a frame with `origin`, `pred_max`, `true_max` (finite scored windows only).
    When the reference model has scored windows for the split, only origins both models scored are used, so
    every model is compared on the same days; otherwise the model's own windows are used."""
    rows = []
    for (model, split), m in maxima.items():
        ref = maxima.get((reference, split))
        paired = m if ref is None or model == reference else m[m["origin"].isin(ref["origin"])]
        n = len(paired)
        ratio = float(paired["pred_max"].mean() / paired["true_max"].mean()) if n and paired["true_max"].mean() > 0 else np.nan
        rows.append(dict(model=model, split=split, windows=n, mean_max_pred_s=float(paired["pred_max"].mean()) if n else np.nan,
                         mean_max_true_s=float(paired["true_max"].mean()) if n else np.nan, ratio=ratio,
                         paired=bool(ref is not None and model != reference)))
    return pd.DataFrame(rows, columns=["model", "split", "windows", "mean_max_pred_s", "mean_max_true_s", "ratio", "paired"])


# ---- financial: best model per month ---------------------------------------------------------

def best_model_per_month(delta: pd.DataFrame) -> pd.DataFrame:
    """For each month, the model with the smallest absolute bill error (TND), and how it compares to the rest."""
    need = {"model", "split", "month", "abs_error_tnd", "error_tnd", "abs_error_pct"}
    if delta is None or delta.empty or need - set(delta.columns):
        return pd.DataFrame(columns=["split", "month", "best_model", "abs_error_tnd", "error_pct", "runner_up", "models"])
    d = delta.dropna(subset=["abs_error_tnd"])
    rows = []
    for (split, month), g in d.groupby(["split", "month"]):
        g = g.sort_values("abs_error_tnd")
        best = g.iloc[0]
        rows.append(dict(split=split, month=month, best_model=best["model"], abs_error_tnd=float(best["abs_error_tnd"]),
                         error_pct=float(best["error_pct"]) if "error_pct" in g else np.nan,
                         runner_up=g.iloc[1]["model"] if len(g) > 1 else "", models=len(g),
                         partial=bool(g["under_95"].iloc[0]) if "under_95" in g else False))
    return pd.DataFrame(rows).sort_values("month").reset_index(drop=True)


# ---- month-by-month consumption overview ----------------------------------------------------

def month_overview(df: pd.DataFrame) -> pd.DataFrame:
    """One row per calendar month of the measured series.

    kWh and peak S use every row (imputed included); cos phi uses non-imputed rows only, computed from the
    month's sum of dEa and dEr as on the bill. Changes compare calendar months, so a missing month gives no
    value rather than a comparison with whatever row happens to come before."""
    month = df["timestamp"].dt.to_period("M")
    g = df.groupby(month)
    out = pd.DataFrame({
        "days": df["timestamp"].dt.floor("D").groupby(month).nunique(),
        "kwh": g["dEa"].sum(min_count=1),
        "peak_s_kva": g["S_avg"].max(),
        "imputed_readings": g["is_imputed"].sum(),
    })
    real = df[~df["is_imputed"].astype(bool)]
    sums = real.groupby(real["timestamp"].dt.to_period("M"))[["dEa", "dEr"]].sum()
    out["cos_phi"] = pd.Series({m: cos_phi_of(r.dEa, r.dEr) for m, r in sums.iterrows()}, dtype=float)
    for name, column in (("kwh", "kwh"), ("peak", "peak_s_kva")):
        for suffix, months in (("prev", 1), ("year", 12)):
            earlier = out[column].reindex(out.index - months).to_numpy(dtype=float)
            now = out[column].to_numpy(dtype=float)
            with np.errstate(invalid="ignore", divide="ignore"):
                out[f"{name}_vs_{suffix}_pct"] = np.where(earlier > 0, 100 * (now / earlier - 1), np.nan)
    out.index = out.index.astype(str)
    return out.rename_axis("month").reset_index()


def spans(flags: pd.Series) -> list:
    """[(start, end)] of consecutive flagged days; `flags` is a boolean series on a daily index."""
    out, start, previous = [], None, None
    for day, flag in flags.items():
        if start is not None and (not flag or day - previous != pd.Timedelta(days=1)):
            out.append((start, previous + pd.Timedelta(days=1)))
            start = None
        if flag:
            start = day if start is None else start
            previous = day
    if start is not None:
        out.append((start, previous + pd.Timedelta(days=1)))
    return out


# ---- window statistics and metrics -----------------------------------------------------------

STEP = pd.Timedelta(minutes=15)
SUMS = ["n", "abs_err", "sq_err", "abs_true", "sum_true", "sq_true", "pde_sum", "pde_n", "max_pred_s", "max_true_s"]
# metric key -> (label, decimals, direction); direction: "low", "high" or "one" (closest to 1.0 is best)
COMPARE_METRICS = {
    "wape": ("WAPE (%)", 3, "low"), "mae": ("MAE", 3, "low"), "rmse": ("RMSE", 3, "low"),
    "r2": ("R\u00b2", 4, "high"), "pde_s": ("PDE_S (%)", 3, "low"), "peak_ratio": ("Peak ratio", 3, "one"),
}


def window_stats(true: np.ndarray, pred: np.ndarray, true_s: np.ndarray, pred_s: np.ndarray) -> pd.DataFrame:
    """Additive statistics of each forecast window ([n,96] arrays, finite windows only).

    Summing them over any set of windows gives exactly the metrics the benchmark harness computes on it."""
    error = pred - true
    max_true, max_pred = true_s.max(axis=1), pred_s.max(axis=1)
    valid = max_true > 0
    return pd.DataFrame({
        "n": np.full(len(true), true.shape[1] if true.ndim == 2 else 0),
        "abs_err": np.abs(error).sum(axis=1), "sq_err": (error ** 2).sum(axis=1),
        "abs_true": np.abs(true).sum(axis=1), "sum_true": true.sum(axis=1), "sq_true": (true ** 2).sum(axis=1),
        "pde_sum": np.where(valid, np.abs(max_pred - max_true) / np.where(valid, max_true, 1.0), 0.0),
        "pde_n": valid.astype(int), "max_pred_s": max_pred, "max_true_s": max_true,
    })


def aggregate_stats(stats: pd.DataFrame, by) -> pd.DataFrame:
    """WAPE, MAE, RMSE, R2, PDE_S and peak ratio for each group of windows."""
    grouped = stats.groupby(by, sort=True)
    t = grouped[SUMS].sum()
    out = pd.DataFrame({"windows": grouped.size()}, index=t.index)

    def ratio(a, b):
        return (a / b.where(b > 0)).astype(float)

    out["wape"] = 100 * ratio(t["abs_err"], t["abs_true"])
    out["mae"] = ratio(t["abs_err"], t["n"])
    out["rmse"] = np.sqrt(ratio(t["sq_err"], t["n"]))
    sst = t["sq_true"] - t["sum_true"] ** 2 / t["n"]
    out["r2"] = 1 - ratio(t["sq_err"], sst)
    out["pde_s"] = 100 * ratio(t["pde_sum"], t["pde_n"])
    out["peak_ratio"] = ratio(t["max_pred_s"], t["max_true_s"])
    return out.reset_index()


def badness(values, metric: str):
    """Turns a metric into 'smaller is better' so rankings and winners work the same way for all of them."""
    direction = COMPARE_METRICS[metric][2]
    if direction == "high":
        return -values
    return (values - 1).abs() if direction == "one" else values


def pairwise(monthly: pd.DataFrame, a: str, b: str, metric: str) -> pd.DataFrame:
    """Month by month: model A, model B, difference (A - B) and which one wins. Months lacking either are left out."""
    wide = monthly[monthly["model"].isin([a, b])].pivot(index="month", columns="model", values=metric)
    if a not in wide or b not in wide:
        return pd.DataFrame(columns=["month", "a", "b", "difference", "winner"])
    wide = wide.dropna(subset=[a, b])
    bad_a, bad_b = badness(wide[a], metric), badness(wide[b], metric)
    winner = np.where(bad_a < bad_b, a, np.where(bad_b < bad_a, b, "tie"))
    return pd.DataFrame({"month": wide.index, "a": wide[a].to_numpy(), "b": wide[b].to_numpy(),
                         "difference": (wide[a] - wide[b]).to_numpy(), "winner": winner})


def pair_with_reference(stats: pd.DataFrame, reference: str = REFERENCE_MODEL):
    """Keep, per split, the origins the reference model scored (the pairing of reports/FORECAST_DL.md).

    Returns (stats, splits_without_reference); a split with no reference keeps each model's own windows."""
    parts, unpaired = [], []
    for split, group in stats.groupby("split", sort=False):
        origins = group.loc[group["model"] == reference, "origin"]
        if origins.empty:
            unpaired.append(split)
            parts.append(group)
        else:
            parts.append(group[group["origin"].isin(origins)])
    return (pd.concat(parts, ignore_index=True) if parts else stats), unpaired


def midnight_common(stats: pd.DataFrame) -> pd.DataFrame:
    """Day-ahead basis: origins at 00:00 that every available model scored, per split (as the bill does)."""
    night = stats[(stats["origin"].dt.hour == 0) & (stats["origin"].dt.minute == 0)]
    parts = []
    for _, group in night.groupby("split", sort=False):
        counts = group.groupby("origin")["model"].nunique()
        parts.append(group[group["origin"].isin(counts[counts == group["model"].nunique()].index)])
    return pd.concat(parts, ignore_index=True) if parts else night


# ---- day-ahead series ------------------------------------------------------------------------

def day_ahead_series(origins: pd.DatetimeIndex, values: np.ndarray) -> pd.Series:
    """Tile 00:00 windows into one series indexed by interval END: step k of an origin is origin + k * 15 min."""
    if len(origins) == 0:
        return pd.Series(dtype=float, index=pd.DatetimeIndex([]))
    offsets = (np.arange(1, values.shape[1] + 1) * STEP.value).astype("timedelta64[ns]")
    times = (origins.to_numpy().astype("datetime64[ns]")[:, None] + offsets[None, :]).ravel()
    return pd.Series(values.ravel(), index=pd.DatetimeIndex(times))


def month_grid(month: str) -> pd.DatetimeIndex:
    """Interval-end timestamps of a month: (first day 00:00, first day of next month 00:00]."""
    period = pd.Period(month, freq="M")
    return pd.date_range(period.start_time + STEP, (period + 1).start_time, freq=STEP)


def bin_series(series: pd.Series, freq: str, total: bool) -> pd.Series:
    """Resample interval-end values by the interval they cover. A period with no value stays a gap (NaN)."""
    shifted = series.copy()
    shifted.index = series.index - STEP
    grouped = shifted.resample(FREQ[freq])
    return grouped.sum(min_count=1) if total else grouped.mean()


def best_of_families(benchmark: Optional[pd.DataFrame], available, families, channel: str = "dEa") -> Optional[str]:
    """Available model of the given families with the lowest VALIDATION WAPE (test is never used to choose)."""
    pool = [m for m in sort_models(available) if family_of(m) in families]
    if not pool:
        return None
    if benchmark is not None and {"model", "split", "channel", "wape_pct"} <= set(benchmark.columns):
        rows = benchmark[(benchmark["split"] == "val") & (benchmark["channel"] == channel)
                         & benchmark["model"].isin(pool)].dropna(subset=["wape_pct"])
        if not rows.empty:
            return rows.sort_values("wape_pct")["model"].iloc[0]
    return pool[0]


# ---- agreement with reports/FORECAST_DL.md ---------------------------------------------------

REPORT_SECTIONS = {"## Results: validation": "val", "## Test (descriptive only)": "test", "### v1 vs v2": "val"}


def parse_report(text: str) -> Dict:
    """{(split, model, metric): value} for the paired WAPE ('wape:dEa') and PDE_S ('pde_s') tables."""
    out, split, header = {}, None, None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("## "):
            split, header = None, None
        if line.startswith("#"):
            split = next((v for k, v in REPORT_SECTIONS.items() if line.startswith(k)), split)
            if line.startswith("### ") and not line.startswith(tuple(REPORT_SECTIONS)) and split == "val":
                header = None
            continue
        if split is None or not line.startswith("|"):
            header = None
            continue
        cells = [c.strip().strip("*") for c in line.strip("|").split("|")]
        if cells[0] == "Model":
            header = cells
            continue
        if header is None or cells[0].startswith("-"):
            continue
        for name, cell in zip(header[1:], cells[1:]):
            if name in ("dEa", "dEr", "P_avg", "S_avg"):
                metric = f"wape:{name}"
            elif name.startswith("WAPE "):
                metric = f"wape:{name[5:]}"
            elif name in ("PDE_S %", "PDE_S"):
                metric = "pde_s"
            else:
                continue
            try:
                out[(split, cells[0], metric)] = float(cell)
            except ValueError:
                pass
    return out


def check_against_report(computed: pd.DataFrame, reference: Dict, channel: str, tolerance: float = 0.00051) -> pd.DataFrame:
    """`computed` has one row per (model, split) with 'wape' (for `channel`) and 'pde_s'."""
    rows = []
    for _, r in computed.iterrows():
        for metric, column in ((f"wape:{channel}", "wape"), ("pde_s", "pde_s")):
            expected = reference.get((r["split"], r["model"], metric))
            if expected is None:
                continue
            rows.append(dict(model=r["model"], split=r["split"], metric=metric, dashboard=float(r[column]),
                             report=expected, matches=bool(abs(r[column] - expected) <= tolerance)))
    return pd.DataFrame(rows, columns=["model", "split", "metric", "dashboard", "report", "matches"])
