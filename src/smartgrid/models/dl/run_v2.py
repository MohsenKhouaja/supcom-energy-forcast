"""Follow-up benchmark: stronger recipe (_v2, 3 seeds, median seed reported) and a peak-aware variant (_peak).

    python -m smartgrid.models.dl.run_v2 --root . --phase all --git-commit <rev>

New run_id; rows of earlier runs in reports/benchmark.csv are never touched. Each (model, seed) trains in an
isolated worker (own-PID watchdog) and saves its scores plus its physical-unit predictions under
cache/dl_v2/<run_id>/. Seeds run interleaved (seed 1 for all models first) so that a budget shortfall drops the
LAST seed of every model equally. The benchmark row of a model is its median seed by validation S_avg WAPE
(lower median for an even count); only that seed's predictions are written to data/predictions/runs/<run_id>/.
Test is scored in each worker only after training stopped, and is descriptive only.
"""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import time
import uuid

import numpy as np
import pandas as pd

from smartgrid.evaluation.benchmark import predict_physical, timed_fit, write_predictions
from smartgrid.evaluation.metrics import append_records, evaluate
from smartgrid.models.dl import DL_MODELS, config
from smartgrid.models.dl.data import load_context, sha256

VARIANTS = ("v2", "peak")


def variant_name(base, variant):
    return f"{base}_{variant}"


def median_seed(values):
    """Seed of the median value of {seed: val_wape}; the lower median for an even count (ties by seed)."""
    ordered = sorted(values.items(), key=lambda item: (item[1], item[0]))
    return ordered[(len(ordered)-1)//2][0]


def plan_seeds(first_seed_seconds, budget, candidates=((3, 3), (3, 2), (3, 1), (2, 2), (2, 1), (1, 1))):
    """Largest (main seeds, peak seeds) that fit the budget, assuming each seed repeats seed 1's time."""
    total, worst = sum(first_seed_seconds.values()), max(first_seed_seconds.values())
    for main, peak in candidates:
        if main*total+peak*worst <= 0.97*budget:
            return main, peak
    return 1, 0


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2)+"\n", encoding="utf-8")
    os.replace(temporary, path)


def scratch(root, run_id):
    return Path(root)/"cache/dl_v2"/run_id


def worker(args):
    from smartgrid.models.dl.forecaster import TorchForecaster
    import torch
    root = args.root.resolve()
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is unavailable; refusing to benchmark on CPU")
    context = load_context(root)
    name = variant_name(args.model, args.variant)
    recipe = config.V2
    model = TorchForecaster(
        args.model, context["table"], device="cuda", seed=args.seed, schedule=recipe["schedule"],
        stride=recipe["stride"], max_epochs=recipe["max_epochs"], patience=recipe["patience"],
        wall_cap_seconds=recipe["wall_cap_seconds"], warmup_steps=recipe["warmup_steps"],
        peak_weight=config.PEAK_WEIGHT if args.variant == "peak" else 0.0,
        progress=lambda info: print(json.dumps(info), flush=True))
    fit_seconds = timed_fit(model, context["origins"]["train"], context["origins"]["val"])
    print(json.dumps(dict(model=name, seed=args.seed, event="fit_done", fit_seconds=fit_seconds,
                          stop=model.stop_reason, best_epoch=model.best_epoch)), flush=True)
    folder = scratch(root, args.run_id)
    folder.mkdir(parents=True, exist_ok=True)
    scores, predict_seconds = {}, {}
    for split in ("val", "test"):
        origins = context["origins"][split]
        prediction, seconds = predict_physical(model, origins, context["scaler"])
        truth = context["physical"][origins[:, None]+np.arange(1, 97)]
        scores[split] = evaluate(truth, prediction, input_space="physical")
        predict_seconds[split] = seconds
        np.save(folder/f"{name}_s{args.seed}_{split}.npy", prediction)
    threshold = None
    if model.peak_threshold is not None:
        scaled = model.peak_threshold.cpu().numpy().astype(float)
        threshold = dict(scaled=scaled.tolist(),
                         physical=(scaled*np.asarray(context["scaler"]["scale"])[2:4]
                                   + np.asarray(context["scaler"]["mean"])[2:4]).tolist())
    atomic_json(folder/f"{name}_s{args.seed}.json", dict(
        name=name, base=args.model, variant=args.variant, seed=args.seed, scores=scores,
        fit_seconds=fit_seconds, predict_seconds=predict_seconds, n_parameters=model.n_parameters,
        peak_rss_mb=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024/1e6, peak_gpu_mb=model.peak_gpu_mb,
        stop_reason=model.stop_reason, best_epoch=model.best_epoch, best_val_loss=model.best_val_loss,
        epochs_run=len(model.history), schedule_epochs=model.schedule_epochs,
        train_origins_used=model.train_origins_used, peak_threshold=threshold, history=model.history,
        recipe=dict(recipe, peak_weight=config.PEAK_WEIGHT if args.variant == "peak" else 0.0,
                    peak_quantile=config.PEAK_QUANTILE, lr=config.MODELS[args.model]["lr"],
                    weight_decay=config.WEIGHT_DECAY, grad_clip=config.GRAD_CLIP, batch=config.BATCH_SIZE,
                    huber_delta=config.HUBER_DELTA, min_lr=config.MIN_LR),
        torch=torch.__version__, device=torch.cuda.get_device_name(0)))


def monitored(args, run, base, variant, seed):
    name = variant_name(base, variant)
    command = [sys.executable, "-m", "smartgrid.models.dl.run_v2", "--root", str(args.root.resolve()),
               "--phase", "worker", "--model", base, "--variant", variant, "--seed", str(seed),
               "--run-id", run["run_id"]]
    limit = config.V2["wall_cap_seconds"]+600
    started, timed_out = time.perf_counter(), False
    with (args.root/f"logs/dl-v2-{name}-s{seed}.log").open("w", encoding="utf-8") as stream:
        process = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT)
        while process.poll() is None:
            if time.perf_counter()-started > limit:
                process.kill()
                process.wait()
                timed_out = True
                break
            time.sleep(2)
    result = dict(name=name, seed=seed, exit_code=process.returncode, timed_out=timed_out,
                  wall_seconds=time.perf_counter()-started, fit_seconds=None)
    saved = scratch(args.root, run["run_id"])/f"{name}_s{seed}.json"
    if process.returncode == 0 and saved.exists():
        result["fit_seconds"] = json.loads(saved.read_text(encoding="utf-8"))["fit_seconds"]
    return result


def aggregate(args, run, context, base, variant, seeds):
    """Append the median-seed rows and write that seed's prediction Parquets."""
    root = args.root.resolve()
    name = variant_name(base, variant)
    folder = scratch(root, run["run_id"])
    results = {seed: json.loads((folder/f"{name}_s{seed}.json").read_text(encoding="utf-8")) for seed in seeds}
    val_wape = {seed: next(r["wape_pct"] for r in item["scores"]["val"] if r["channel"] == "S_avg")
                for seed, item in results.items()}
    chosen = median_seed(val_wape)
    item = results[chosen]
    source_hash = sha256(context["directory"]/"em_virtual.parquet")
    scaler_hash = sha256(context["directory"]/"scaler.json")
    rows = []
    for split in ("val", "test"):
        origins = context["origins"][split]
        prediction = np.load(folder/f"{name}_s{chosen}_{split}.npy")
        truth = context["physical"][origins[:, None]+np.arange(1, 97)]
        origin_hash = sha256(context["directory"]/context["metadata"]["origin_files"][split])
        provenance = dict(schema_version=1, source_sha256=source_hash, origins_sha256=origin_hash,
                          scaler_sha256=scaler_hash, units="kWh,kvarh,kW,kVA", horizon=96,
                          prediction_space="physical", calendar_status=context["metadata"]["calendar_status"],
                          model_status=item["stop_reason"], seed=chosen, seeds_run=",".join(map(str, seeds)),
                          selection="median seed by validation S_avg WAPE", framework=f"torch {item['torch']}")
        path = write_predictions(root/"data/predictions", name, split, run["run_id"], origins,
                                 context["frame"].index, truth, prediction, provenance)
        common = dict(schema_version=1, run_id=run["run_id"], run_utc=run["run_utc"], git_commit=run["git_commit"],
                      model=name, split=split, n_parameters=item["n_parameters"], fit_seconds=item["fit_seconds"],
                      predict_seconds=item["predict_seconds"][split], peak_rss_mb=item["peak_rss_mb"],
                      predictions_path=path.relative_to(root).as_posix(), source_sha256=source_hash,
                      origins_sha256=origin_hash, scaler_sha256=scaler_hash,
                      calendar_status=context["metadata"]["calendar_status"])
        rows.extend(dict(common, **row) for row in item["scores"][split])
    benchmark = root/"reports/benchmark.csv"
    existing = pd.read_csv(benchmark)
    if ((existing.run_id == run["run_id"]) & (existing.model == name)).any():
        raise ValueError(f"{name} already scored for {run['run_id']}")
    append_records(benchmark, rows)
    return dict(name=name, seeds=list(seeds), chosen_seed=chosen, val_wape_s=val_wape)


def orchestrate(args):
    root = args.root.resolve()
    run = dict(run_id=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")+"_"+uuid.uuid4().hex[:8],
               run_utc=datetime.now(timezone.utc).isoformat(), git_commit=args.git_commit,
               recipe=dict(config.V2, seeds=list(config.SEEDS), budget_seconds=config.GPU_BUDGET_SECONDS,
                           peak_weight=config.PEAK_WEIGHT, peak_quantile=config.PEAK_QUANTILE),
               workers=[], aggregates={}, notes=[])
    state = root/"logs/dl-v2-run.json"
    atomic_json(state, run)
    context = load_context(root)

    def spent():
        return sum(w["fit_seconds"] or 0.0 for w in run["workers"])

    def launch(base, variant, seed):
        print("START", variant_name(base, variant), seed, flush=True)
        result = monitored(args, run, base, variant, seed)
        run["workers"].append(result)
        atomic_json(state, run)
        print("RESULT", json.dumps(result), flush=True)
        return result["exit_code"] == 0 and result["fit_seconds"] is not None

    done = {base: [] for base in DL_MODELS}
    first = {}
    for base in DL_MODELS:
        if launch(base, "v2", config.SEEDS[0]):
            done[base].append(config.SEEDS[0])
            first[base] = run["workers"][-1]["fit_seconds"]
    if not first:
        raise RuntimeError("No v2 model finished")
    main_seeds, peak_seeds = plan_seeds(first, config.GPU_BUDGET_SECONDS)
    run["notes"].append(f"plan after seed 1: {main_seeds} main seed(s), up to {peak_seeds} peak seed(s); "
                        f"seed-1 fit seconds {first}")
    for seed in config.SEEDS[1:main_seeds]:
        for base in first:
            if spent()+config.V2["wall_cap_seconds"] > config.GPU_BUDGET_SECONDS and \
                    spent()+first[base] > 0.97*config.GPU_BUDGET_SECONDS:
                run["notes"].append(f"budget stop before {variant_name(base, 'v2')} seed {seed}")
                continue
            if launch(base, "v2", seed):
                done[base].append(seed)
    for base, seeds in done.items():
        if seeds:
            run["aggregates"][variant_name(base, "v2")] = aggregate(args, run, context, base, "v2", seeds)
            atomic_json(state, run)
    def chosen_wape(base):
        item = run["aggregates"][variant_name(base, "v2")]
        return item["val_wape_s"][item["chosen_seed"]]

    best = min((m for m in done if done[m]), key=chosen_wape)
    run["best_v2"] = best
    per_run = float(np.mean([w["fit_seconds"] for w in run["workers"] if w["name"] == variant_name(best, "v2")
                             and w["fit_seconds"]]))
    affordable = int((config.GPU_BUDGET_SECONDS*0.97-spent())//per_run)
    n_peak = max(0, min(peak_seeds if peak_seeds else 1, affordable, len(config.SEEDS)))
    run["notes"].append(f"best v2 model {best}; GPU seconds spent {spent():.0f}; peak seeds planned {n_peak}")
    peak_done = []
    for seed in config.SEEDS[:n_peak]:
        if launch(best, "peak", seed):
            peak_done.append(seed)
    if peak_done:
        run["aggregates"][variant_name(best, "peak")] = aggregate(args, run, context, best, "peak", peak_done)
    run["gpu_fit_seconds_total"] = spent()
    run["finished_utc"] = datetime.now(timezone.utc).isoformat()
    atomic_json(state, run)
    print("DL_V2_DONE", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--phase", choices=["all", "worker"], required=True)
    parser.add_argument("--model", choices=DL_MODELS)
    parser.add_argument("--variant", choices=VARIANTS, default="v2")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--run-id")
    parser.add_argument("--git-commit", default="unknown")
    args = parser.parse_args()
    (worker if args.phase == "worker" else orchestrate)(args)


if __name__ == "__main__":
    main()
