"""Paired scoring and peak-shrinkage diagnostics, read from persisted predictions only.

No model is re-run. The paired support of a split is: origins whose truth and
SeasonalNaiveDaily forecast are finite, further restricted per model to origins
where that model's own forecast is finite (24,168 of 25,124 validation origins).
"""

from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

from smartgrid.evaluation.metrics import evaluate
from smartgrid.models.base import CHANNELS, HORIZON

REFERENCE = "SeasonalNaiveDaily"


def _matrix(column):
    values = column.combine_chunks()
    return values.flatten().to_numpy(zero_copy_only=False).reshape(len(values), HORIZON)


def read_predictions(path):
    """Return origin_index [n], truth [n,96,4], prediction [n,96,4] (physical units)."""
    table = pq.read_table(path)
    truth = np.stack([_matrix(table[f"true_{c}"]) for c in CHANNELS], axis=-1)
    prediction = np.stack([_matrix(table[f"pred_{c}"]) for c in CHANNELS], axis=-1)
    return table["origin_index"].to_numpy(), truth, prediction


def prediction_paths(root, benchmark, split):
    rows = benchmark.loc[(benchmark.split == split) & (benchmark.channel == "S_avg")]
    return {row.model: Path(root)/row.predictions_path for row in rows.drop_duplicates("model", keep="last").itertuples()}


def paired_support(root, benchmark, split):
    """Return truth, per-model predictions and the Daily-paired masks (never re-scored)."""
    paths = prediction_paths(root, benchmark, split)
    origins, truth, daily = read_predictions(paths[REFERENCE])
    reference_ok = np.isfinite(truth).all(axis=(1, 2)) & np.isfinite(daily).all(axis=(1, 2))
    models = {}
    for model, path in paths.items():
        model_origins, model_truth, prediction = read_predictions(path)
        if not np.array_equal(model_origins, origins) or not np.allclose(model_truth, truth, equal_nan=True):
            raise ValueError(f"{model} {split}: origins/truth differ from the Daily reference")
        models[model] = dict(prediction=prediction, mask=reference_ok & np.isfinite(prediction).all(axis=(1, 2)))
    return truth, reference_ok, models


def paired_scores(truth, support):
    """Harness metrics (physical units) on each model's paired windows; None if not evaluated."""
    result = {}
    for model, item in support.items():
        if not item["mask"].any():
            result[model] = None
            continue
        rows = evaluate(truth[item["mask"]], item["prediction"][item["mask"]], input_space="physical")
        result[model] = dict(n=int(item["mask"].sum()), rows={row["channel"]: row for row in rows})
    return result


def derived_peak(series):
    """Pmax/Smax definition used throughout: the maximum over the 96-step horizon."""
    return np.asarray(series).max(axis=-1)


def peak_shrinkage(true_series, predicted_series, edges=None):
    """true/predicted [n,96] for one channel. Ratio = mean(max pred) / mean(max true).

    A ratio below 1 means predicted horizon peaks are systematically too low.
    Quartile groups use `edges` (three cut points of the TRUE maxima), shared by
    all models so their groups contain the same windows.
    """
    true_peak, predicted_peak = derived_peak(true_series), derived_peak(predicted_series)
    result = dict(n=len(true_peak), mean_true_peak=float(true_peak.mean()),
                  mean_predicted_peak=float(predicted_peak.mean()))
    result["ratio"] = result["mean_predicted_peak"]/result["mean_true_peak"]
    result["share_below_true_pct"] = float((predicted_peak < true_peak).mean()*100)
    if edges is not None:
        group = np.searchsorted(edges, true_peak, side="right")
        result["quartile_ratios"] = [
            float(predicted_peak[group == q].mean()/true_peak[group == q].mean()) if (group == q).any() else np.nan
            for q in range(4)]
    return result
