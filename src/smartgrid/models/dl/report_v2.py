"""v2 / _peak sections of FORECAST_DL.md and the extended PEAK_SHRINKAGE.md. Reads artifacts only."""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from smartgrid.evaluation.metrics import evaluate
from smartgrid.models.base import CHANNELS
from . import DL_MODELS, config
from .diagnostics import peak_shrinkage
from .report import TREES, number, sparkline, table

PEAK_NAME = "_peak"


def v1_convergence_section(histories):
    rows = []
    for m, h in histories.items():
        frame = pd.DataFrame(h["history"])
        best, last = frame.iloc[h["best_epoch"]-1], frame.iloc[-1]
        rows.append([m, h["epochs_run"], h["best_epoch"], f"{h['epochs_run']-h['best_epoch']} / {h['protocol']['patience']}",
                     f"{h['best_val_loss']:.4f}", f"{best.train_loss:.4f} / {best.val_loss:.4f}",
                     f"{last.train_loss:.4f} / {last.val_loss:.4f}", f"{h['fit_seconds']:.1f}",
                     f"{h['fit_seconds']/h['epochs_run']:.2f}"])
    spans = [h["fit_seconds"]/h["epochs_run"] for h in histories.values()]
    bests = [h["best_epoch"] for h in histories.values()]
    return ["## v1 convergence (why all three stopped within 42 s)", "",
            table(["Model", "Epochs run", "Best epoch", "Patience used", "Best val loss", "Train / val at best",
                   "Train / val at stop", "Fit s", "s / epoch"], rows), "",
            f"Each epoch took only {min(spans):.1f}-{max(spans):.1f} s (every 4th origin = {next(iter(histories.values()))['train_origins_used']:,} "
            f"windows, 72 steps) and validation loss bottomed at epoch {min(bests)}-{max(bests)}. Patience 8 then ended each run "
            "8 epochs later, while train loss kept falling and validation loss rose: an overfit/shift stop, not a time or budget stop.", ""]


def load_seed_runs(root, run, name):
    folder = Path(root)/"cache/dl_v2"/run["run_id"]
    return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(folder.glob(f"{name}_s*.json"))]


def seed_arrays(root, run, name, seed, split):
    return np.load(Path(root)/"cache/dl_v2"/run["run_id"]/f"{name}_s{seed}_{split}.npy")


def per_seed_metrics(root, run, name, split_data, split):
    """Paired-window metrics of every seed of `name` on the Daily-paired origins of `split`."""
    truth, reference_ok = split_data["truth"], split_data["reference_ok"]
    edges = np.quantile(truth[reference_ok][:, :, 3].max(axis=1), [.25, .5, .75])
    out = []
    for item in load_seed_runs(root, run, name):
        prediction = seed_arrays(root, run, name, item["seed"], split)
        mask = reference_ok & np.isfinite(prediction).all(axis=(1, 2))
        rows = {r["channel"]: r for r in evaluate(truth[mask], prediction[mask], input_space="physical")}
        shrink = peak_shrinkage(truth[mask][:, :, 3], prediction[mask][:, :, 3], edges)
        out.append(dict(seed=item["seed"], n=int(mask.sum()), rows=rows, ratio=shrink["ratio"],
                        q4=shrink["quartile_ratios"][3], fit_seconds=item["fit_seconds"],
                        epochs=item["epochs_run"], best_epoch=item["best_epoch"], stop=item["stop_reason"],
                        planned=item["schedule_epochs"], steps_per_epoch=-(-item["train_origins_used"]//config.BATCH_SIZE),
                        final_lr=item["history"][-1]["lr"], base_lr=item["recipe"]["lr"]))
    return out


def mean_std(values, digits=3):
    values = np.asarray(values, dtype=float)
    if len(values) == 1:
        return f"{values[0]:.{digits}f} (1 seed)"
    return f"{values.mean():.{digits}f} ± {values.std(ddof=1):.{digits}f}"


def v2_report(root, run1, run2, dl, histories, data, models, benchmark):
    val, test = data["val"], data["test"]
    v2_names = [f"{m}_v2" for m in dl if f"{m}_v2" in models]
    peak_names = [m for m in models if m.endswith(PEAK_NAME)]
    seeds = {name: per_seed_metrics(root, run2, name, val, "val") for name in (*v2_names, *peak_names)}
    lines = ["", "# Follow-up: stronger recipe (_v2) and peak-aware variant (_peak)", "",
             f"Run `{run2['run_id']}`; the rows of run `{run1['run_id']}` are unchanged. Same harness, same Daily-paired origins, same "
             "35-column schema. Benchmark rows are the **median seed by validation S_avg WAPE** (lower median for an even "
             "count); the tables below give mean ± std over all seeds that ran. Test is descriptive only.", ""]
    lines += v1_convergence_section(histories)
    recipe = run2["recipe"]
    spent = run2.get("gpu_fit_seconds_total", 0.0)
    lines += ["## v2 recipe", "",
              f"Stride {recipe['stride']} (every eligible train origin), patience {recipe['patience']}, max {recipe['max_epochs']} epochs, "
              f"cosine learning rate with {recipe['warmup_steps']}-step warm-up to {config.MIN_LR:g}, dropout 0.1, weight decay "
              f"{config.WEIGHT_DECAY:g}, gradient clip {config.GRAD_CLIP}, fp16 autocast with float32 head, cap "
              f"{recipe['wall_cap_seconds']//60} min per run, seeds {list(recipe['seeds'])}. The cosine is planned after epoch 2 over "
              "the epochs that fit the remaining cap (at most 80), so a time-limited run still anneals fully. "
              f"Total fit time of all runs: {spent/60:.1f} min of a {recipe['budget_seconds']//60}-min GPU budget. "
              + "; ".join(run2["notes"])+".", ""]
    seed_rows = []
    for name in (*v2_names, *peak_names):
        items = seeds[name]
        seed_rows.append([name, len(items), ", ".join(str(i["seed"]) for i in items),
                          mean_std([i["epochs"] for i in items], 1), mean_std([i["planned"] for i in items], 0),
                          mean_std([i["best_epoch"] for i in items], 1),
                          f"{np.mean([i['best_epoch']*i['steps_per_epoch'] for i in items]):.0f}",
                          f"{100*np.mean([i['final_lr']/i['base_lr'] for i in items]):.0f}%",
                          ", ".join(sorted({i["stop"] for i in items})), mean_std([i["fit_seconds"] for i in items], 1)])
    lines += [table(["Model", "Seeds", "Seed ids", "Epochs run", "Cosine planned (epochs)", "Best epoch", "Steps to best",
                          "lr at stop / base", "Stopped by", "Fit s"], seed_rows), ""]
    v1_steps = {m: histories[m]["best_epoch"]*-(-histories[m]["train_origins_used"]//config.BATCH_SIZE) for m in dl}
    lines += ["`Steps to best` = best epoch x steps per epoch (288 at stride 1, 72 at stride 4). v1 steps to best: "
              + ", ".join(f"{m} {v}" for m, v in v1_steps.items())+". Validation therefore peaked after about the same number "
              "of optimiser steps whether or not 4x more (heavily overlapping, one-step-shifted) windows were available per epoch, "
              "and early stopping ended each run while the cosine schedule was still near its starting rate; the schedule never "
              "annealed, so the 'cosine' part of the recipe was not really tested.", ""]
    # mean +- std WAPE
    rows = []
    for name in (*v2_names, *peak_names):
        items = seeds[name]
        rows.append([name, len(items), *[mean_std([i["rows"][c]["wape_pct"] for i in items]) for c in CHANNELS],
                     mean_std([i["rows"]["S_avg"]["pde_s_pct"] for i in items]), mean_std([i["ratio"] for i in items])])
    lines += ["### Validation WAPE (%), mean ± std over seeds (paired origins)", "",
              table(["Model", "Seeds", *CHANNELS, "PDE_S %", "Peak ratio (S)"], rows), "",
              "The std is across training seeds only (sample std, n-1); with 2-3 seeds it is itself a rough number.", ""]
    # v1 vs v2 vs peak vs trees (median seed rows)
    shown = [m for m in (*TREES, *[x for b in dl for x in (b, f"{b}_v2", *[p for p in peak_names if p == b+PEAK_NAME])]) if m in models]
    support = val["support"]
    edges = np.quantile(val["truth"][val["reference_ok"]][:, :, 3].max(axis=1), [.25, .5, .75])
    table_rows, columns = [], {}
    for m in shown:
        item = val["scores"][m]
        mask = support[m]["mask"]
        shrink = peak_shrinkage(val["truth"][mask][:, :, 3], support[m]["prediction"][mask][:, :, 3], edges)
        columns[m] = [item["rows"][c]["wape_pct"] for c in CHANNELS]+[item["rows"]["P_avg"]["pde_p_pct"],
                                                                     item["rows"]["S_avg"]["pde_s_pct"], shrink["ratio"], shrink["quartile_ratios"][3]]
    best = [min(columns, key=lambda m: columns[m][k]) for k in range(6)]
    for m in shown:
        cells = [f"**{columns[m][k]:.3f}**" if k < 6 and best[k] == m else f"{columns[m][k]:.3f}" for k in range(8)]
        table_rows.append([m, *cells])
    lines += ["### v1 vs v2 vs _peak vs trees (validation, median-seed benchmark rows, paired origins)", "",
              "WAPE % per target, PDE %, and the peak ratio mean(max pred S)/mean(max true S) overall and in the top-demand "
              "quartile Q4 (1.0 = unbiased). Best WAPE/PDE per column in bold. Trees are the single-fit models of the earlier run.", "",
              table(["Model", *[f"WAPE {c}" for c in CHANNELS], "PDE_P", "PDE_S", "Ratio S", "Ratio S, Q4"], table_rows), ""]
    # peak variant compare (val and test, mean +- std)
    if peak_names:
        peak = peak_names[0]
        plain = peak[:-len(PEAK_NAME)]+"_v2"
        compare, means = [], {}
        for split, split_data in (("val", val), ("test", test)):
            for name in (plain, peak):
                items = per_seed_metrics(root, run2, name, split_data, split)
                means[(split, name)] = dict(pde_s=np.mean([i["rows"]["S_avg"]["pde_s_pct"] for i in items]),
                                            wape_s=np.mean([i["rows"]["S_avg"]["wape_pct"] for i in items]),
                                            wape_dea=np.mean([i["rows"]["dEa"]["wape_pct"] for i in items]),
                                            ratio=np.mean([i["ratio"] for i in items]), q4=np.mean([i["q4"] for i in items]))
                compare.append([split, name, len(items), mean_std([i["rows"]["S_avg"]["pde_s_pct"] for i in items]),
                                mean_std([i["rows"]["P_avg"]["pde_p_pct"] for i in items]),
                                mean_std([i["rows"]["S_avg"]["wape_pct"] for i in items]),
                                mean_std([i["rows"]["dEa"]["wape_pct"] for i in items]),
                                mean_std([i["ratio"] for i in items]), mean_std([i["q4"] for i in items])])
        lines += ["### Peak-aware variant vs the same model without it", "",
                  f"`{peak}` = `{plain}` recipe with the Huber loss plus an extra term on the top-decile targets: for P_avg and "
                  f"S_avg, every target element at or above the train-set p{int(config.PEAK_QUANTILE*100)} of that channel "
                  f"(scaled space) gets weight 1 + {config.PEAK_WEIGHT:g} = {1+config.PEAK_WEIGHT:g}; all other elements weight 1. "
                  "The validation objective used for early stopping is the same weighted loss. Mean ± std over seeds.", "",
                  table(["Split", "Model", "Seeds", "PDE_S %", "PDE_P %", "WAPE S_avg", "WAPE dEa", "Peak ratio (S)", "Ratio, Q4"], compare), ""]
        v, w = means[("val", plain)], means[("val", peak)]
        t_, u_ = means[("test", plain)], means[("test", peak)]
        lines += [f"**Result.** On validation the peak-aware loss changes PDE_S from {v['pde_s']:.2f}% to {w['pde_s']:.2f}% "
                  f"({w['pde_s']-v['pde_s']:+.2f} pp), the overall S peak ratio from {v['ratio']:.3f} to {w['ratio']:.3f} and the "
                  f"top-quartile ratio from {v['q4']:.3f} to {w['q4']:.3f}, at a cost of {w['wape_s']-v['wape_s']:+.2f} pp S_avg WAPE "
                  f"and {w['wape_dea']-v['wape_dea']:+.2f} pp dEa WAPE. On test (descriptive): PDE_S {t_['pde_s']:.2f}% -> "
                  f"{u_['pde_s']:.2f}%, ratio {t_['ratio']:.3f} -> {u_['ratio']:.3f}, S WAPE {u_['wape_s']-t_['wape_s']:+.2f} pp.", ""]
        thresholds = [i for i in load_seed_runs(root, run2, peak) if i["peak_threshold"]]
        if thresholds:
            t = thresholds[0]["peak_threshold"]["physical"]
            lines += [f"Train p90 thresholds (physical): P_avg {t[0]:.1f} kW, S_avg {t[1]:.1f} kVA.", ""]
    # data-driven reading of v2 vs v1 vs trees
    reading = ["### Reading", ""]
    for base in dl:
        new = f"{base}_v2"
        if new not in models:
            continue
        better = [c for c in CHANNELS if val["scores"][new]["rows"][c]["wape_pct"] < val["scores"][base]["rows"][c]["wape_pct"]]
        delta = np.mean([val["scores"][new]["rows"][c]["wape_pct"]-val["scores"][base]["rows"][c]["wape_pct"] for c in CHANNELS])
        reading.append(f"- {new} vs {base} (median seed, val WAPE): better on {len(better)}/4 targets ({', '.join(better) or 'none'}); "
                       f"mean change {delta:+.2f} pp (negative = v2 better).")
    for c in CHANNELS:
        tree = min((m for m in TREES if val["scores"].get(m)), key=lambda m: val["scores"][m]["rows"][c]["wape_pct"])
        deep = min(v2_names, key=lambda m: val["scores"][m]["rows"][c]["wape_pct"])
        reading.append(f"- {c}: best v2 `{deep}` {val['scores'][deep]['rows'][c]['wape_pct']:.3f}% vs best tree `{tree}` "
                       f"{val['scores'][tree]['rows'][c]['wape_pct']:.3f}%.")
    lines += reading+[""]
    # learning curves of the median-seed runs
    lines += ["## v2 learning curves (median seed)", ""]
    for name in (*v2_names, *peak_names):
        agg = run2["aggregates"][name]
        item = next(i for i in load_seed_runs(root, run2, name) if i["seed"] == agg["chosen_seed"])
        frame = pd.DataFrame(item["history"])
        lines += [f"### {name} (seed {item['seed']})", "",
                  f"Train `{sparkline(frame.train_loss)}` {frame.train_loss.iloc[0]:.4f} -> {frame.train_loss.iloc[-1]:.4f}; validation "
                  f"`{sparkline(frame.val_loss)}` {frame.val_loss.iloc[0]:.4f} -> {frame.val_loss.iloc[-1]:.4f}; best epoch "
                  f"{item['best_epoch']} of {item['epochs_run']} (cosine planned over {item['schedule_epochs']} epochs); stopped by "
                  f"`{item['stop_reason']}`; fit {item['fit_seconds']:.0f} s.", "",
                  "<details><summary>Per-epoch table</summary>", "",
                  table(["Epoch", "Train loss", "Val loss", "Val plain Huber", "Val MAE (scaled)", "lr", "Elapsed s"],
                        [[int(r.epoch), f"{r.train_loss:.4f}", f"{r.val_loss:.4f}", f"{r.val_plain_huber:.4f}",
                          f"{r.val_mae_scaled:.4f}", f"{r.lr:.1e}", f"{r.elapsed_seconds:.0f}"] for r in frame.itertuples()]), "",
                  "</details>", ""]
    return lines, v2_names, peak_names
