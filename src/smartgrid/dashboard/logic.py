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

# Fixed entity colours (reference categorical slots, light mode). A colour never follows rank.
SPLIT_COLOURS = {"val": "#257de0", "test": "#f47230"}
MODEL_ORDER = [
    "Persistence", "SeasonalNaiveDaily", "SeasonalNaiveWeekly", "RandomForest", "XGBoost", "SVR",
    "GRU", "TCN", "Transformer",
]
SLOTS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
MODEL_COLOURS = {m: SLOTS[i % len(SLOTS)] for i, m in enumerate(MODEL_ORDER)}
INK, MUTED = "#191919", "#666666"

FAMILIES = {
    "Persistence": "Baseline", "SeasonalNaiveDaily": "Baseline", "SeasonalNaiveWeekly": "Baseline",
    "RandomForest": "Tree ensemble", "XGBoost": "Tree ensemble", "SVR": "Kernel",
    "GRU": "Deep learning", "LSTM": "Deep learning", "TCN": "Deep learning", "Transformer": "Deep learning",
}

METRICS = {
    "WAPE (%)": "wape_pct", "MAE": "mae", "RMSE": "rmse", "R²": "r2",
    "PDE-P (%)": "pde_p_pct", "PDE-S (%)": "pde_s_pct",
    "Parameters": "n_parameters", "Fit time (s)": "fit_seconds", "Predict time (s)": "predict_seconds",
}


def model_colour(model: str) -> str:
    if model in MODEL_COLOURS:
        return MODEL_COLOURS[model]
    return SLOTS[(len(MODEL_ORDER) + sum(map(ord, model))) % len(SLOTS)]


def family_of(model: str) -> str:
    return FAMILIES.get(model, "Other")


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
