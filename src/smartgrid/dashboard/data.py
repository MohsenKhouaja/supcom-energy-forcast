"""Read-only loaders for the dashboard. Every loader returns None (or an empty result) when a source is missing.

Sources (local only, never written): data/processed/em_virtual.parquet, reports/benchmark.csv,
data/predictions/runs/*/*.parquet, reports/DELTA_FACTURE.csv. SMARTGRID_ROOT overrides the repo root.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, Optional, Tuple

import numpy as np
import pandas as pd
import streamlit as st

from .logic import FALLBACK_SUBSCRIBED_KVA

REPO_ROOT = Path(__file__).resolve().parents[3]
H = 96
STEP = pd.Timedelta(minutes=15)


def root() -> Path:
    return Path(os.environ.get("SMARTGRID_ROOT") or REPO_ROOT)


def _stamp(path: Path) -> float:
    return path.stat().st_mtime if path.exists() else 0.0


def source_paths(base: Path) -> Dict[str, Path]:
    return {
        "EM_VIRTUAL": base / "data" / "processed" / "em_virtual.parquet",
        "Benchmark": base / "reports" / "benchmark.csv",
        "Predictions": base / "data" / "predictions" / "runs",
        "ΔFacture": base / "reports" / "DELTA_FACTURE.csv",
    }


@st.cache_data(show_spinner=False)
def _em_virtual(path: str, stamp: float) -> Optional[pd.DataFrame]:
    p = Path(path)
    if not p.exists():
        return None
    df = pd.read_parquet(p, columns=["timestamp", "dEa", "dEr", "P_avg", "S_avg", "PF", "is_imputed"])
    return df.sort_values("timestamp").reset_index(drop=True)


def load_em_virtual(base: Path) -> Optional[pd.DataFrame]:
    p = source_paths(base)["EM_VIRTUAL"]
    return _em_virtual(str(p), _stamp(p))


@st.cache_data(show_spinner=False)
def _csv(path: str, stamp: float) -> Optional[pd.DataFrame]:
    p = Path(path)
    return pd.read_csv(p) if p.exists() else None


def load_benchmark(base: Path) -> Optional[pd.DataFrame]:
    p = source_paths(base)["Benchmark"]
    return _csv(str(p), _stamp(p))


def load_delta(base: Path) -> Optional[pd.DataFrame]:
    p = source_paths(base)["ΔFacture"]
    return _csv(str(p), _stamp(p))


def prediction_files(base: Path) -> Dict[Tuple[str, str], Path]:
    """(model, split) -> newest run's parquet. Models whose predictions were never exported are absent."""
    runs = source_paths(base)["Predictions"]
    found: Dict[Tuple[str, str], Path] = {}
    if not runs.is_dir():
        return found
    for run in sorted(p for p in runs.iterdir() if p.is_dir()):
        for f in sorted(run.glob("*_*.parquet")):
            model, _, split = f.stem.rpartition("_")
            if model and split in ("val", "test"):
                found[(model, split)] = f
    return found


@st.cache_data(show_spinner=False)
def load_origins(path: str, stamp: float) -> pd.DataFrame:
    """origin_timestamp and is_scored for one prediction file (cheap: two columns)."""
    df = pd.read_parquet(path, columns=["origin_timestamp", "is_scored"])
    return df.sort_values("origin_timestamp").reset_index(drop=True)


@st.cache_data(show_spinner=False)
def load_window(path: str, stamp: float, origin: pd.Timestamp, channel: str) -> Optional[dict]:
    """One 96-step window: timestamps, truth and prediction for a channel; None if the origin is absent."""
    import pyarrow.parquet as pq

    cols = ["origin_timestamp", "target_start", "is_scored", f"true_{channel}", f"pred_{channel}"]
    t = pq.read_table(path, columns=cols, filters=[("origin_timestamp", "=", origin)]).to_pandas()
    if t.empty:
        return None
    row = t.iloc[0]
    start = pd.Timestamp(row.target_start)
    return dict(
        time=pd.DatetimeIndex([start + STEP * k for k in range(H)]),
        true=np.asarray(row[f"true_{channel}"], dtype=float),
        pred=np.asarray(row[f"pred_{channel}"], dtype=float),
        scored=bool(row.is_scored),
    )


@st.cache_data(show_spinner=False)
def forecast_s_peaks(files: Tuple[Tuple[str, str, str, float], ...]) -> pd.DataFrame:
    """Per (model, split): peak forecast S and how many scored windows reach each threshold level.

    `files` is ((model, split, path, mtime), ...) so the cache refreshes when a file changes."""
    import pyarrow.parquet as pq

    rows = []
    for model, split, path, _ in files:
        t = pq.read_table(path, columns=["origin_timestamp", "is_scored", "pred_S_avg", "true_S_avg"])
        pred = _window_matrix(t.column("pred_S_avg"))
        true = _window_matrix(t.column("true_S_avg"))
        scored = t.column("is_scored").to_numpy(zero_copy_only=False).astype(bool)
        scored &= np.isfinite(pred).all(axis=1) & np.isfinite(true).all(axis=1)
        origins = t.column("origin_timestamp").to_pandas()[scored].reset_index(drop=True)
        wmax = pred[scored].max(axis=1) if scored.any() else np.array([])
        rows.append(dict(
            model=model, split=split, scored_windows=int(scored.sum()),
            peak_forecast_s=float(wmax.max()) if len(wmax) else np.nan,
            peak_origin=origins[int(wmax.argmax())] if len(wmax) else pd.NaT,
            peak_actual_s=float(true[scored].max()) if scored.any() else np.nan,
            window_max=wmax,
        ))
    return pd.DataFrame(rows)


@st.cache_data(show_spinner=False)
def s_window_maxima(files: Tuple[Tuple[str, str, str, float], ...]) -> Dict[Tuple[str, str], pd.DataFrame]:
    """(model, split) -> per scored window: origin, max predicted S, max true S. A file that cannot be read,
    or has no scored window, is left out (the caller reports it as 'no result')."""
    import pyarrow.parquet as pq

    out = {}
    for model, split, path, _ in files:
        try:
            t = pq.read_table(path, columns=["origin_timestamp", "is_scored", "pred_S_avg", "true_S_avg"])
            pred, true = _window_matrix(t.column("pred_S_avg")), _window_matrix(t.column("true_S_avg"))
        except Exception:
            continue
        ok = t.column("is_scored").to_numpy(zero_copy_only=False).astype(bool)
        ok &= np.isfinite(pred).all(axis=1) & np.isfinite(true).all(axis=1)
        if ok.any():
            out[(model, split)] = pd.DataFrame({"origin": t.column("origin_timestamp").to_pandas()[ok].to_numpy(),
                                                "pred_max": pred[ok].max(axis=1), "true_max": true[ok].max(axis=1)})
    return out


def _window_matrix(column) -> np.ndarray:
    col = column.combine_chunks()
    return col.values.to_numpy(zero_copy_only=False).reshape(len(col), -1).astype(float)


def subscribed_kva(base: Path) -> float:
    """Subscribed power from the tariff config, falling back to the 600 kVA default."""
    try:
        from smartgrid.billing import load_tariff

        cfg = base / "configs" / "tariff.yaml"
        return float(load_tariff(cfg if cfg.exists() else None).subscribed_power_kva)
    except Exception:  # a broken or missing tariff file must not take the dashboard down
        return FALLBACK_SUBSCRIBED_KVA
