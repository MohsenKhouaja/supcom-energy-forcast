"""Deep-learning benchmark runner: GRU, TCN, then Transformer (only if both finished).

    python -m smartgrid.models.dl.run --root . --phase all --git-commit <rev>

Each model trains in an isolated worker process under an own-PID watchdog, then
is scored with the EXISTING harness on the same validation/test origins and
appended to reports/benchmark.csv (35-column schema) under ONE new run_id.
Test is scored once, after training stopped, and is descriptive only.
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


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2)+"\n", encoding="utf-8")
    os.replace(temporary, path)


def worker(args):
    from smartgrid.models.dl.forecaster import TorchForecaster
    import torch
    root = args.root.resolve()
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is unavailable; refusing to benchmark on CPU")
    context = load_context(root)
    benchmark_path = root/"reports/benchmark.csv"
    existing = pd.read_csv(benchmark_path)
    if ((existing.run_id == args.run_id) & (existing.model == args.model)).any():
        raise ValueError(f"{args.model} already scored for {args.run_id}; refusing to rescore")
    frame, scaler = context["frame"], context["scaler"]
    source_hash = sha256(context["directory"]/"em_virtual.parquet")
    scaler_hash = sha256(context["directory"]/"scaler.json")
    model = TorchForecaster(args.model, context["table"], device="cuda",
                            progress=lambda info: print(json.dumps(info), flush=True))
    fit_seconds = timed_fit(model, context["origins"]["train"], context["origins"]["val"])
    print(json.dumps(dict(model=args.model, event="fit_done", fit_seconds=fit_seconds, stop=model.stop_reason,
                          best_epoch=model.best_epoch)), flush=True)
    outputs = []
    for split in ("val", "test"):
        origins = context["origins"][split]
        prediction, predict_seconds = predict_physical(model, origins, scaler)
        truth = context["physical"][origins[:, None]+np.arange(1, 97)]
        scores = evaluate(truth, prediction, input_space="physical")
        origin_hash = sha256(context["directory"]/context["metadata"]["origin_files"][split])
        provenance = dict(schema_version=1, source_sha256=source_hash, origins_sha256=origin_hash,
                          scaler_sha256=scaler_hash, units="kWh,kvarh,kW,kVA", horizon=96,
                          prediction_space="physical", calendar_status=context["metadata"]["calendar_status"],
                          model_status=model.stop_reason, seed=config.SEED, framework=f"torch {torch.__version__}")
        path = write_predictions(root/"data/predictions", args.model, split, args.run_id, origins, frame.index,
                                 truth, prediction, provenance)
        outputs.append((split, scores, predict_seconds, path, source_hash, origin_hash, scaler_hash))
    peak_rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024/1e6
    rows = []
    for split, scores, predict_seconds, path, source_hash, origin_hash, scaler_hash in outputs:
        common = dict(schema_version=1, run_id=args.run_id, run_utc=args.run_utc, git_commit=args.git_commit,
                      model=args.model, split=split, n_parameters=model.n_parameters, fit_seconds=fit_seconds,
                      predict_seconds=predict_seconds, peak_rss_mb=peak_rss_mb,
                      predictions_path=path.relative_to(root).as_posix(), source_sha256=source_hash,
                      origins_sha256=origin_hash, scaler_sha256=scaler_hash,
                      calendar_status=context["metadata"]["calendar_status"])
        rows.extend(dict(common, **row) for row in scores)
    append_records(benchmark_path, rows)
    atomic_json(root/f"logs/dl-{args.model}-history.json", dict(
        model=args.model, run_id=args.run_id, family=config.MODELS[args.model]["family"],
        settings=config.MODELS[args.model], seed=config.SEED, stop_reason=model.stop_reason,
        best_epoch=model.best_epoch, best_val_loss=model.best_val_loss, epochs_run=len(model.history),
        train_origins_used=model.train_origins_used, n_parameters=model.n_parameters,
        fit_seconds=fit_seconds, predict_seconds={split: item for split, _, item, *_ in outputs},
        peak_rss_mb=peak_rss_mb, peak_gpu_mb=model.peak_gpu_mb, torch=torch.__version__,
        device=torch.cuda.get_device_name(0),
        protocol=dict(batch=config.BATCH_SIZE, stride=config.TRAIN_ORIGIN_STRIDE, max_epochs=config.MAX_EPOCHS,
                      patience=config.PATIENCE, wall_cap_seconds=config.WALL_CAP_SECONDS,
                      huber_delta=config.HUBER_DELTA, weight_decay=config.WEIGHT_DECAY,
                      precision="fp16 autocast + float32 head"),
        history=model.history))
    print(json.dumps(dict(model=args.model, event="scored", rows=len(rows), peak_rss_mb=peak_rss_mb)), flush=True)


def monitored(args, name, run):
    """Run one worker; the watchdog only ever kills the child this runner created."""
    command = [sys.executable, "-m", "smartgrid.models.dl.run", "--root", str(args.root.resolve()),
               "--phase", "worker", "--model", name, "--run-id", run["run_id"], "--run-utc", run["run_utc"],
               "--git-commit", run["git_commit"]]
    limit = config.WALL_CAP_SECONDS+600
    started = time.perf_counter()
    timed_out = False
    with (args.root/f"logs/dl-{name}.log").open("w", encoding="utf-8") as stream:
        process = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT)
        while process.poll() is None:
            if time.perf_counter()-started > limit:
                process.kill()
                process.wait()
                timed_out = True
                break
            time.sleep(2)
    return dict(model=name, exit_code=process.returncode, timed_out=timed_out,
                elapsed_seconds=time.perf_counter()-started)


def orchestrate(args):
    root = args.root.resolve()
    run = dict(run_id=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")+"_"+uuid.uuid4().hex[:8],
               run_utc=datetime.now(timezone.utc).isoformat(), git_commit=args.git_commit, models={})
    atomic_json(root/"logs/dl-run.json", run)
    for name in DL_MODELS:
        earlier = [run["models"].get(item) for item in DL_MODELS[:DL_MODELS.index(name)]]
        if name == "Transformer" and not all(item and item["exit_code"] == 0 for item in earlier):
            run["models"][name] = dict(model=name, skipped=True, reason="first two models did not both finish")
        else:
            print("START", name, flush=True)
            run["models"][name] = monitored(args, name, run)
        atomic_json(root/"logs/dl-run.json", run)
        print("RESULT", json.dumps(run["models"][name]), flush=True)
    run["finished_utc"] = datetime.now(timezone.utc).isoformat()
    atomic_json(root/"logs/dl-run.json", run)
    print("DL_BENCHMARK_DONE", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--phase", choices=["all", "worker", "report"], required=True)
    parser.add_argument("--model", choices=DL_MODELS)
    parser.add_argument("--run-id")
    parser.add_argument("--run-utc")
    parser.add_argument("--git-commit", default="unknown")
    args = parser.parse_args()
    if args.phase == "worker":
        worker(args)
    elif args.phase == "report":
        from smartgrid.models.dl.report import write_reports
        write_reports(args.root.resolve())
    else:
        orchestrate(args)


if __name__ == "__main__":
    main()
