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
    known = [m for m in MODEL_ORDER if m in set(models)]
    return known + sorted(set(models) - set(known))


# ---- history ---------------------------------------------------------------------------------

FREQ = {"15 min": "15min", "Hourly": "1h", "Daily": "1D"}


def resample(df: pd.DataFrame, freq: str) -> pd.DataFrame:
    """dEa is summed (kWh per bin); P_avg and S_avg are averaged; imputed_rows counts imputed 15-min rows."""
    g = df.set_index("timestamp").resample(FREQ[freq])
    out = pd.DataFrame({
        "dEa": g["dEa"].sum(min_count=1),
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
