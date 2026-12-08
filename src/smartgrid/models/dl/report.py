"""Render reports/FORECAST_DL.md and reports/PEAK_SHRINKAGE.md from persisted artifacts.

Reads benchmark.csv, the saved prediction Parquets and logs/dl-*-history.json.
No model is trained or re-scored here, and nothing under data/ is modified.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from smartgrid.models.base import CHANNELS, HORIZON
from . import DL_MODELS, config
from .diagnostics import REFERENCE, paired_scores, paired_support, peak_shrinkage

ORDER = ("Persistence", "SeasonalNaiveDaily", "SeasonalNaiveWeekly", "RandomForest", "XGBoost", "SVR", *DL_MODELS,
         *[f"{m}_v2" for m in DL_MODELS], *[f"{m}_peak" for m in DL_MODELS])
V2_SUFFIXES = ("_v2", "_peak")
TREES = ("RandomForest", "XGBoost")
SPARK = "▁▂▃▄▅▆▇█"


def table(headers, rows):
    lines = ["| "+" | ".join(headers)+" |", "|"+"---|"*len(headers)]
    lines += ["| "+" | ".join(str(cell) for cell in row)+" |" for row in rows]
    return "\n".join(lines)


def number(value, digits=3):
    return "NA" if value is None or not np.isfinite(value) else f"{value:.{digits}f}"


def sparkline(values):
    values = np.asarray(values, dtype=float)
    if not len(values):
        return ""
    low, high = values.min(), values.max()
    scaled = np.zeros(len(values), int) if high == low else ((values-low)/(high-low)*7).round().astype(int)
    return "".join(SPARK[i] for i in scaled)


def day_block_wape_difference(truth, support, first, second, channel, draws=2000, seed=0):
    """WAPE(first)-WAPE(second) in points on shared paired windows, day-block bootstrap 95% CI."""
    mask = support[first]["mask"] & support[second]["mask"]
    c = CHANNELS.index(channel)
    y = truth[mask][:, :, c]
    error = [np.abs(support[m]["prediction"][mask][:, :, c]-y).sum(axis=1) for m in (first, second)]
    day = np.asarray(support["_origin_index"])[mask]//HORIZON
    _, group = np.unique(day, return_inverse=True)
    sums = np.stack([np.bincount(group, weights=w) for w in (error[0], error[1], np.abs(y).sum(axis=1))], axis=1)
    point = 100*(sums[:, 0].sum()-sums[:, 1].sum())/sums[:, 2].sum()
    rng = np.random.default_rng(seed)
    picks = rng.integers(0, len(sums), size=(draws, len(sums)))
    totals = sums[picks].sum(axis=1)
    boot = 100*(totals[:, 0]-totals[:, 1])/totals[:, 2]
    return point, float(np.quantile(boot, .025)), float(np.quantile(boot, .975)), int(mask.sum()), len(sums)


def load_everything(root):
    benchmark = pd.read_csv(root/"reports/benchmark.csv")
    run = json.loads((root/"logs/dl-run.json").read_text(encoding="utf-8"))
    present = set(benchmark.loc[benchmark.run_id == run["run_id"], "model"])
    dl = [m for m in DL_MODELS if m in present]
    histories = {m: json.loads((root/f"logs/dl-{m}-history.json").read_text(encoding="utf-8")) for m in dl}
    data = {}
    for split in ("val", "test"):
        truth, reference_ok, support = paired_support(root, benchmark, split)
        from .diagnostics import prediction_paths, read_predictions
        origins = read_predictions(prediction_paths(root, benchmark, split)[REFERENCE])[0]
        support["_origin_index"] = origins
        scores = paired_scores(truth, {k: v for k, v in support.items() if not k.startswith("_")})
        data[split] = dict(truth=truth, reference_ok=reference_ok, support=support, scores=scores)
    models = [m for m in ORDER if m in data["val"]["scores"]]
    return benchmark, run, dl, histories, data, models


def leaderboard(split_data, models, metric, channel):
    values = {}
    for m in models:
        item = split_data["scores"][m]
        values[m] = None if item is None else item["rows"][channel][metric]
    finite = {m: v for m, v in values.items() if v is not None and np.isfinite(v)}
    best = min(finite, key=finite.get) if finite else None
    return values, best


def metric_table(split_data, models, metric, channels, digits=3):
    best = {c: leaderboard(split_data, models, metric, c)[1] for c in channels}
    rows = []
    for m in models:
        item = split_data["scores"][m]
        cells = []
        for c in channels:
            v = None if item is None else item["rows"][c][metric]
            text = "not evaluated" if item is None else number(v, digits)
            cells.append(f"**{text}**" if best[c] == m else text)
        rows.append([m, "—" if item is None else item["n"], *cells])
    return table(["Model", "Paired windows", *channels], rows), best


def forecast_report(root, benchmark, run, dl, histories, data, models):
    val, test = data["val"], data["test"]
    wape_val, best_wape = metric_table(val, models, "wape_pct", CHANNELS)
    wape_test, best_test = metric_table(test, models, "wape_pct", CHANNELS)
    pde_val = []
    for m in models:
        item = val["scores"][m]
        pde_val.append([m, "not evaluated", "", "", ""] if item is None else
                       [m, number(item["rows"]["P_avg"]["pde_p_pct"]), number(item["rows"]["S_avg"]["pde_s_pct"]),
                        number(item["rows"]["S_avg"]["rmse"]), number(item["rows"]["S_avg"]["r2"], 4)])
    cost_rows = []
    for m in dl:
        h = histories[m]
        cost_rows.append([m, h["family"], f"{h['n_parameters']:,}", number(h["fit_seconds"], 1),
                          number(h["predict_seconds"]["val"], 2), number(h["predict_seconds"]["test"], 2),
                          number(h["peak_rss_mb"], 0), number(h["peak_gpu_mb"], 0), h["epochs_run"],
                          h["best_epoch"], h["stop_reason"]])
    lines = [
        "# Deep-learning benchmark: GRU, TCN, Transformer", "",
        f"Run `{run['run_id']}` (rows appended to `reports/benchmark.csv`, 35-column schema, unchanged). "
        "Data, splits, scaler and metrics are the existing ones: windows X[672,11] -> y[96,4] gathered lazily by "
        "origin index, the saved train-only `scaler.json`, and the same harness that scored the baselines, "
        "Random Forest and XGBoost. All metrics below are physical-unit metrics. Validation is the selection "
        "split; **test is descriptive only** and was scored once, after training had stopped.", "",
        "## Models", "",
        "One model per family, each with a single joint linear head mapping the encoder features to 96x4 "
        "(dEa, dEr, P_avg, S_avg). Pmax and Smax are not outputs: they are the maximum over the 96-step horizon of "
        "P_avg and S_avg, exactly as for every other model.", "",
        table(["Model", "Family", "Encoder", "Head"], [
            ["GRU", "recurrent", "2-layer GRU, hidden 128, dropout 0.1; final top-layer hidden state (128)", "Linear 128 -> 384"],
            ["TCN", "convolutional", "8 residual blocks x 2 dilated causal convs (kernel 3, dilations 1..128, 64 channels, "
             "receptive field 1,021 >= 672); last time step (64)", "Linear 64 -> 384"],
            ["Transformer", "attention", "42 patches of 16 steps (16x11 -> d_model 64), learned positions, 2 pre-norm "
             "encoder layers, 4 heads, FF 256; last token + mean token (128)", "Linear 128 -> 384"]]), "",
        "## Training protocol (fixed before any result was seen)", "",
        f"Huber loss (delta {config.HUBER_DELTA}) in scaled space; AdamW (weight decay {config.WEIGHT_DECAY}), lr 1e-3 "
        f"(Transformer 5e-4), {config.WARMUP_STEPS}-step warm-up, lr x{config.PLATEAU_FACTOR} after "
        f"{config.PLATEAU_PATIENCE} epochs without improvement; gradient clip {config.GRAD_CLIP}; fp16 autocast with a "
        f"float32 head and GradScaler; batch {config.BATCH_SIZE}; every {config.TRAIN_ORIGIN_STRIDE}th eligible train "
        f"origin ({next(iter(histories.values()))['train_origins_used']:,} of 73,640 eligible); early stopping on "
        f"validation Huber loss over ALL validation origins (patience {config.PATIENCE}, max {config.MAX_EPOCHS} epochs), "
        f"best-validation weights restored; hard cap {config.WALL_CAP_SECONDS//60} min per model on `fit`; seed "
        f"{config.SEED}; one NVIDIA A40. Dropout is active in training only.", "",
        "## Results: validation, paired origins", "",
        f"WAPE (%) of each model on the validation origins where the Daily seasonal-naive forecast and the model's own "
        f"forecast are both finite ({val['scores'][REFERENCE]['n']:,} of {len(val['reference_ok']):,} origins; the other "
        "origins lack an observed lag-96 history). Lower is better; best per channel in bold. Everything is recomputed "
        "from the saved prediction Parquets with the existing `evaluate`, so tree and deep models are scored on identical windows.", "",
        wape_val, "", "Peak-demand error (PDE, %, relative error of the horizon maximum), S_avg RMSE (kVA) and R2, same windows:", "",
        table(["Model", "PDE_P %", "PDE_S %", "S_avg RMSE kVA", "S_avg R2"], pde_val), ""]
    # Best model per target, with uncertainty versus the best non-deep model.
    lines += ["### Best model per target (validation)", ""]
    ci_rows, n_days = [], 0
    for c in CHANNELS:
        winner = best_wape[c]
        trees = {m: val["scores"][m]["rows"][c]["wape_pct"] for m in TREES if val["scores"].get(m)}
        best_tree = min(trees, key=trees.get) if trees else None
        deep = {m: val["scores"][m]["rows"][c]["wape_pct"] for m in dl if val["scores"].get(m)}
        best_deep = min(deep, key=deep.get) if deep else None
        text = f"{number(val['scores'][winner]['rows'][c]['wape_pct'])}" if winner else "NA"
        if best_deep and best_tree:
            point, low, high, n, n_days = day_block_wape_difference(val["truth"], val["support"], best_deep, best_tree, c)
            verdict = "deep model lower" if high < 0 else "tree model lower" if low > 0 else "interval includes 0"
            ci_rows.append([c, winner, text, best_deep, best_tree, f"{point:+.3f}", f"[{low:+.3f}, {high:+.3f}]", verdict])
    lines += [table(["Target", "Lowest WAPE", "WAPE %", "Best deep", "Best tree", "Deep - tree (pp)",
                     "95% day-block bootstrap", "Reading"], ci_rows), "",
              f"The bootstrap resamples whole days ({n_days} "
              "days) of the shared paired windows, so overlapping rolling forecasts are not treated as independent. "
              "It reflects day-to-day sampling only, NOT seed-to-seed training variance (one seed per model).", ""]
    daily = val["scores"][REFERENCE]["rows"]
    beaten = []
    for m in dl:
        wins = [c for c in CHANNELS if val["scores"][m]["rows"][c]["wape_pct"] < daily[c]["wape_pct"]]
        beaten.append(f"{m} beats Daily seasonal-naive on {len(wins)}/4 targets by WAPE ({', '.join(wins) or 'none'})")
    lines += ["; ".join(beaten)+".", "",
              "## Test (descriptive only)", "",
              "Same definition and same pairing on the test origins. These numbers were not used to choose, stop or tune anything.", "",
              wape_test, "",
              "## Cost", "",
              table(["Model", "Family", "Parameters", "Fit s", "Predict s (val)", "Predict s (test)", "Peak RSS MB",
                     "Peak GPU MB", "Epochs", "Best epoch", "Stopped by"], cost_rows), "",
              "`Fit s` is the harness-timed `fit` call: all epochs, per-epoch validation passes and CUDA warm-up. "
              "`Predict s` times only `model.predict` on 25,124 validation / 25,500 test origins (GPU, results copied to host). "
              "Peak RSS is the worker process high-water mark (host memory, includes the CUDA context); peak GPU is the "
              "maximum allocated tensor memory. Parameters are all trainable weights, which is not comparable with the "
              "stored-split counts reported for trees.", "",
              "## Learning curves", "",
              "Train loss is the mean Huber loss over the epoch with dropout on; validation loss is the Huber loss over all "
              "validation origins with dropout off (scaled units; the lower, the better). The two are not directly comparable "
              "as a generalisation gap because of dropout and because validation is a later period.", ""]
    for m in dl:
        h = histories[m]
        frame = pd.DataFrame(h["history"])
        lines += [f"### {m}", "",
                  f"Train `{sparkline(frame.train_loss)}` {frame.train_loss.iloc[0]:.4f} -> {frame.train_loss.iloc[-1]:.4f}; "
                  f"validation `{sparkline(frame.val_loss)}` {frame.val_loss.iloc[0]:.4f} -> {frame.val_loss.iloc[-1]:.4f}; "
                  f"best epoch {h['best_epoch']} of {h['epochs_run']} (val loss {h['best_val_loss']:.4f}); stopped by `{h['stop_reason']}`.", "",
                  "<details><summary>Per-epoch table</summary>", "",
                  table(["Epoch", "Train loss", "Val loss", "Val MAE (scaled)", "lr", "Elapsed s"],
                        [[int(r.epoch), f"{r.train_loss:.4f}", f"{r.val_loss:.4f}", f"{r.val_mae_scaled:.4f}",
                          f"{r.lr:.1e}", f"{r.elapsed_seconds:.0f}"] for r in frame.itertuples()]), "",
                  "</details>", ""]
    skipped = [m for m in DL_MODELS if m not in dl]
    lines += ["## Honest limits", "",
              "- **One seed per model, no hyperparameter search.** Architectures and learning rates were fixed in advance; a "
              "different seed or tuned settings could reorder close results. Gaps of a few tenths of a point are not interpretable.",
              "- **Overfitting, not the time budget, was the binding limit.** "
              + "; ".join(f"{m}: best epoch {histories[m]['best_epoch']} of {histories[m]['epochs_run']}, "
                          f"{histories[m]['fit_seconds']:.0f} s" for m in dl)
              + f". Every run stopped by early stopping, far inside the {config.WALL_CAP_SECONDS//60}-minute cap; validation loss "
              "bottomed early and then rose while train loss kept falling. Training used every 4th eligible origin (as "
              "instructed); more origins, stronger regularisation or tuning were not tried, so these results are a first-pass "
              "baseline per family, not the best each family can do.",
              "- **Validation is not an unbiased estimate for these models:** it chose the early-stopping epoch. Only the "
              "test split is untouched by that choice, and it is descriptive.",
              "- **No future calendar input.** The deep models see only the 672 past steps (the specified X[672,11]); the "
              "tree models were given known future calendar features (including the reconstructed non-working-day flag) "
              "for each target step. The deep models can infer clock and weekday from the last input row but cannot see "
              "an upcoming holiday, so any gap on non-working days is partly an input difference, not purely a family difference.",
              "- **Different parameter and cost semantics.** Trainable weights versus stored tree/support-vector entries; "
              "GPU versus 2 CPU threads. Fit times are not a like-for-like efficiency ranking.",
              "- **The SVR did not complete within its budget** and has no forecast, so it is shown as not evaluated.",
              "- **Single temporal split, single site.** Results do not establish how the models generalise to other periods "
              "or meters; the non-working-day labels remain reconstructed, not official.",
              "- **fp16 autocast and cuDNN** make runs repeatable in practice but not guaranteed bit-identical across hardware.",
              "- Model weights were not persisted (outside the allowed write scope); predictions are, so every number here is "
              "reproducible from the Parquets but a model cannot be re-queried without retraining."]
    if skipped:
        lines.append(f"- **Not run:** {', '.join(skipped)} (see `logs/dl-run.json`).")
    lines += ["", "Peak behaviour is analysed separately in [PEAK_SHRINKAGE.md](PEAK_SHRINKAGE.md).", ""]
    return "\n".join(lines)


def shrinkage_section(split, split_data, models):
    """Peak shrinkage for S_avg (and P_avg) on the Daily-paired windows."""
    truth, support = split_data["truth"], split_data["support"]
    base = split_data["reference_ok"]
    edges = np.quantile(truth[base][:, :, 3].max(axis=1), [.25, .5, .75])
    rows, results = [], {}
    for m in models:
        mask = support[m]["mask"]
        if not mask.any():
            rows.append([m, "—", "not evaluated", "", "", "", "", "", "", "", ""])
            continue
        s = peak_shrinkage(truth[mask][:, :, 3], support[m]["prediction"][mask][:, :, 3], edges)
        p = peak_shrinkage(truth[mask][:, :, 2], support[m]["prediction"][mask][:, :, 2])
        results[m] = s
        q = s["quartile_ratios"]
        rows.append([m, f"{s['n']:,}", number(s["mean_true_peak"], 2), number(s["mean_predicted_peak"], 2),
                     f"**{s['ratio']:.3f}**", f"{(1-s['ratio'])*100:+.1f}%", f"{s['share_below_true_pct']:.1f}",
                     *[number(v, 3) for v in q], number(p["ratio"], 3)])
    headers = ["Model", "Windows", "Mean max true S (kVA)", "Mean max predicted S (kVA)", "Ratio pred/true",
               "Shrinkage", "% windows peak too low", "Q1 (lowest peaks)", "Q2", "Q3", "Q4 (highest peaks)", "Ratio, P_avg"]
    # headers has 12 names; align rows (the quartile columns are four, P ratio one).
    cleaned = []
    for r in rows:
        r = list(r)
        if len(r) < len(headers):
            r += [""]*(len(headers)-len(r))
        cleaned.append(r[:len(headers)])
    return table(headers, cleaned), results


def pytest_block(root):
    log = Path(root)/"logs/dl-pytest.log"
    if not log.exists():
        return []
    return ["## Pytest", "", "```text", *log.read_text(encoding="utf-8").rstrip().splitlines()[-4:], "```", ""]


def peak_report(data, models, dl, histories, learned_names=None, extra=()):
    sections = {split: shrinkage_section(split, data[split], models) for split in ("val", "test")}
    val_results = sections["val"][1]
    learned = [m for m in (learned_names or (*TREES, *dl)) if m in val_results]
    low = min(learned, key=lambda m: val_results[m]["ratio"])
    high = max(learned, key=lambda m: val_results[m]["ratio"])
    top = {m: val_results[m]["quartile_ratios"][3] for m in learned}
    worst_top = min(top, key=top.get)
    lines = [
        "# Peak shrinkage diagnostic", "",
        "Question: do the forecasts systematically understate the highest apparent power in a 24-hour window? For every "
        "window the horizon maximum of S_avg is taken from the truth and from the forecast "
        f"(`max over the {HORIZON} steps`, the definition of Smax used throughout). The diagnostic is "
        "**mean(max predicted S) / mean(max true S)** over the paired windows. A ratio of 1 is unbiased; below 1 means "
        "predicted peaks are too low on average. Computed from the saved prediction Parquets only; no model was re-run.", "",
        "Windows: the validation origins where the Daily seasonal-naive forecast and the model's own forecast are both "
        "finite (the same pairing as FORECAST_ML.md/FORECAST_DL.md). Quartiles Q1-Q4 split those windows by the TRUE "
        "horizon maximum, with cut points shared by all models; Q4 holds the highest-demand windows, where peak billing "
        "risk lies. The last column gives the same ratio for P_avg.", "",
        "## Validation (selection split)", "", sections["val"][0], "",
        "## Test (descriptive only)", "", sections["test"][0], "",
        "## Reading", "",
        "- **Every learned model underestimates the mean horizon peak on validation**: "
        + ", ".join(f"{m} {val_results[m]['ratio']:.3f}" for m in learned)
        + f". Least shrinkage: {high}; most: {low}.",
        "- The loss is largest where it matters most. In the highest-demand quartile (Q4) the ratios fall to "
        + ", ".join(f"{m} {top[m]:.3f}" for m in learned) + f" ({worst_top} lowest). Part of this is regression to the mean "
        "(quartiles are defined by the TRUE maximum, so any imperfect forecaster looks low in Q4 and high in Q1), so compare "
        "models with each other, not with 1.",
        "- Persistence holds the last value flat, so its horizon maximum is just the current level: it shrinks the most and "
        "says nothing about learned peaks. The two seasonal-naive forecasts copy a real earlier profile, so their mean peak "
        "height is about right (ratio near 1, slightly above). That is unbiased height, not a better peak forecast: their "
        "peak timing is poorer on most targets (see the WAPE/PDE tables in FORECAST_ML.md and FORECAST_DL.md).",
        "- Models trained with squared-error-type or Huber losses estimate a conditional centre of the distribution; a forecast "
        "that is right on average at each step but smooth has a lower horizon maximum than reality, because the true maximum "
        "is the largest of 96 noisy values. This is consistent with the ratios, but the table does not prove the cause.",
        "- Consequence: Pmax/Smax derived as the maximum of a learned P_avg/S_avg forecast should be expected to be biased "
        "low. It is not an unbiased peak-demand estimate; anything billed on the peak would need a correction or a direct "
        "peak/quantile model.",
        "- SeasonalNaiveWeekly has fewer windows (its lag-672 history is observed on fewer origins), so its row covers a slightly "
        "different set than the others.",
        "- The diagnostic is a ratio of means, not a calibrated bias estimate. The v1 rows are single seeds and the v2 rows are "
        "the median of 2-3 seeds, so small differences between learned models should not be over-read.", "", *extra]
    return "\n".join(lines)


def write_reports(root):
    root = Path(root)
    benchmark, run, dl, histories, data, models = load_everything(root)
    v1_models = [m for m in models if not m.endswith(V2_SUFFIXES)]
    text = forecast_report(root, benchmark, run, dl, histories, data, v1_models)
    state = root/"logs/dl-v2-run.json"
    if state.exists():
        from .report_v2 import v2_report
        run2 = json.loads(state.read_text(encoding="utf-8"))
        extra_lines, v2_names, peak_names = v2_report(root, run, run2, dl, histories, data, models, benchmark)
        text += "\n".join(extra_lines)
        learned = (*TREES, *dl, *v2_names, *peak_names)
        peak_text = peak_report(data, models, dl, histories, learned_names=learned,
                                extra=peak_variant_notes(data, v2_names, peak_names))
    else:
        peak_text = peak_report(data, v1_models, dl, histories)
    text += "\n"+"\n".join(pytest_block(root))
    (root/"reports/FORECAST_DL.md").write_text(text, encoding="utf-8")
    (root/"reports/PEAK_SHRINKAGE.md").write_text(peak_text, encoding="utf-8")
    print("REPORTS_WRITTEN", flush=True)


def peak_variant_notes(data, v2_names, peak_names):
    """Short comparison of the peak-aware model with its plain v2 counterpart (median-seed rows)."""
    if not peak_names:
        return ["## Peak-aware variant", "", "No _peak model was run.", ""]
    val, test = data["val"], data["test"]
    peak = peak_names[0]
    plain = peak[:-len("_peak")]+"_v2"
    edges = np.quantile(val["truth"][val["reference_ok"]][:, :, 3].max(axis=1), [.25, .5, .75])
    rows = []
    for split, split_data in (("val", val), ("test", test)):
        edge = np.quantile(split_data["truth"][split_data["reference_ok"]][:, :, 3].max(axis=1), [.25, .5, .75])
        for m in (plain, peak):
            item = split_data["support"][m]
            mask = item["mask"]
            s = peak_shrinkage(split_data["truth"][mask][:, :, 3], item["prediction"][mask][:, :, 3], edge)
            score = split_data["scores"][m]["rows"]
            rows.append([split, m, f"{s['ratio']:.3f}", *[f"{q:.3f}" for q in s["quartile_ratios"]],
                         f"{score['S_avg']['pde_s_pct']:.3f}", f"{score['S_avg']['wape_pct']:.3f}"])
    return ["## Peak-aware variant (median-seed rows)", "",
            f"`{peak}` (Huber + {config.PEAK_WEIGHT:g}x extra weight on top-decile P_avg/S_avg targets) against `{plain}`. "
            "Seed-level mean ± std are in FORECAST_DL.md.", "",
            table(["Split", "Model", "Ratio S", "Q1", "Q2", "Q3", "Q4", "PDE_S %", "WAPE S %"], rows), ""]
