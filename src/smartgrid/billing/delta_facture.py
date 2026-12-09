"""ΔFacture: the bill error of a forecasting model.

A month is assembled from non-overlapping day-ahead forecasts: the window whose origin is 00:00 of a
day covers (00:00, 24:00] of that day (interval timestamps mark the interval end), so one window per
day tiles the month without overlap. Predicted and actual months use exactly the same days (the days
every available model could score), so the error never comes from different coverage. Both are billed
from monthly kWh, cos phi from monthly sum(dEa) and sum(dEr), and maximum S, then compared on the net.
Headline statistics use months with >= 95% day coverage; partial months stay in the CSV (`partial`).
`*_depassement_alert` flags max S above the subscribed power; no penalty is computed.

Run:  python -m smartgrid.billing.delta_facture [--run-dir DIR ...] [--out reports/DELTA_FACTURE.csv]
Without --run-dir every run under data/predictions/runs is pooled (a model that appears in several runs
is taken from the newest one), and the common days are those every pooled model could score.
"""

from __future__ import annotations

import argparse
import calendar
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from .config import Tariff, load_tariff
from .engine import compute_bill, period_energy

H = 96
ARRAYS = ("true_dEa", "true_dEr", "true_S_avg", "pred_dEa", "pred_dEr", "pred_S_avg")
READ = ("model", "split", "origin_timestamp", "is_scored", "exclusion_reason", *ARRAYS)
MIN_COVERAGE = 0.95  # headline statistics use months with at least this share of days covered
ROOT = Path(__file__).resolve().parents[3]

Windows = Dict[str, np.ndarray]  # array name -> [n_days, 96]


def latest_run_dir(root: Path) -> Path:
    return all_run_dirs(root)[-1]


def all_run_dirs(root: Path) -> List[Path]:
    """Every run directory under `root`, oldest first (run ids start with a UTC timestamp)."""
    runs = sorted(p for p in Path(root).iterdir() if p.is_dir())
    if not runs:
        raise FileNotFoundError(f"no run directories under {root}")
    return runs


def _as_list(run_dirs) -> List[Path]:
    return [Path(run_dirs)] if isinstance(run_dirs, (str, Path)) else [Path(p) for p in run_dirs]


def load_day_ahead_runs(run_dirs):
    """Like `load_day_ahead`, over one or several run directories (oldest first; a newer run replaces a
    model that an older run also holds). Returns (data, unavailable, run_of) with run_of[(model, split)]
    = the run directory name the arrays came from."""
    data, unavailable, run_of = {}, {}, {}
    for run_dir in _as_list(run_dirs):
        part, missing = _load_one_run(run_dir)
        for key, value in part.items():
            data[key], run_of[key] = value, run_dir.name
            unavailable.pop(f"{key[0]}/{key[1]}", None)
        for name, why in missing.items():
            model, split = name.rsplit("/", 1)
            if (model, split) not in data:
                unavailable[name] = why
    return data, unavailable, run_of


def load_day_ahead(run_dir) -> Tuple[Dict[Tuple[str, str], Tuple[pd.DatetimeIndex, Windows]], Dict[str, str]]:
    """Per (model, split): the 00:00 origins that were scored and finite, with their [n,96] arrays.

    Also returns {"model/split": reason} for files with no usable 00:00 origin."""
    data, unavailable, _ = load_day_ahead_runs(run_dir)
    return data, unavailable


def _load_one_run(run_dir: Path):
    data, unavailable = {}, {}
    for path in sorted(Path(run_dir).glob("*.parquet")):
        frame = pd.read_parquet(path, columns=list(READ))
        midnight = (frame.origin_timestamp.dt.hour == 0) & (frame.origin_timestamp.dt.minute == 0)
        frame = frame[midnight].sort_values("origin_timestamp")
        arrays = {k: np.stack([np.asarray(v, dtype=float) for v in frame[k]]) if len(frame) else np.empty((0, H))
                  for k in ARRAYS}
        keep = frame.is_scored.to_numpy(bool) & np.all([np.isfinite(a).all(axis=1) for a in arrays.values()], axis=0)
        model, split = frame.model.iloc[0] if len(frame) else path.stem.rpartition("_")[0], path.stem.rpartition("_")[2]
        if not keep.any():
            reasons = frame.exclusion_reason.value_counts().to_dict() if len(frame) else {}
            unavailable[f"{model}/{split}"] = f"no scored finite 00:00 origin: {reasons}"
            continue
        data[(model, split)] = (
            pd.DatetimeIndex(frame.origin_timestamp[keep]),
            {k: a[keep] for k, a in arrays.items()},
        )
    return data, unavailable


def common_origins(data) -> Dict[str, pd.DatetimeIndex]:
    """Per split, the 00:00 origins usable by every available model."""
    out: Dict[str, pd.DatetimeIndex] = {}
    for (_, split), (origins, _) in data.items():
        out[split] = origins if split not in out else out[split].intersection(origins)
    return out


def _bill_inputs(origins, windows, prefix, rows, mode, tariff):
    kwh = windows[f"{prefix}_dEa"][rows]
    inputs = dict(
        kwh=float(kwh.sum()),
        kvarh=float(windows[f"{prefix}_dEr"][rows].sum()),
        max_s_kva=float(windows[f"{prefix}_S_avg"][rows].max()),
    )
    if mode == "time_of_use":
        offsets = np.arange(H) * np.timedelta64(15, "m")  # interval start = end - 15 min = origin + k*15 min
        starts = pd.DatetimeIndex((origins[rows].to_numpy()[:, None] + offsets[None, :]).ravel())
        inputs["period_kwh"] = period_energy(starts, kwh.ravel(), tariff)
    return inputs


def delta_facture(
    run_dir,
    tariff: Optional[Tariff] = None,
    mode: str = "uniform",
    subscribed_kva=None,
) -> Tuple[pd.DataFrame, Dict[str, str]]:
    """One row per (model, split, month). error = predicted - actual, in TND of the modelled bill lines."""
    tariff = tariff or load_tariff()
    data, unavailable, run_of = load_day_ahead_runs(run_dir)
    days = common_origins(data)
    rows: List[dict] = []
    for (model, split), (origins, windows) in sorted(data.items()):
        pos = origins.get_indexer(days[split])
        for month, month_pos in pd.Series(pos, index=days[split]).groupby(days[split].to_period("M")):
            sel = month_pos.to_numpy()
            kw = dict(mode=mode, subscribed_kva=subscribed_kva, tariff=tariff)
            actual_in = _bill_inputs(origins, windows, "true", sel, mode, tariff)
            pred_in = _bill_inputs(origins, windows, "pred", sel, mode, tariff)
            actual, pred = compute_bill(**actual_in, **kw), compute_bill(**pred_in, **kw)
            err = pred.total - actual.total
            days_in_month = calendar.monthrange(month.year, month.month)[1]
            row = dict(
                run_id=run_of[(model, split)], model=model, split=split, month=str(month), tariff_mode=mode,
                days_covered=len(sel), days_in_month=days_in_month,
                coverage=len(sel) / days_in_month, partial=len(sel) / days_in_month < MIN_COVERAGE,
                actual_kwh=actual_in["kwh"], pred_kwh=pred_in["kwh"],
                actual_kvarh=actual_in["kvarh"], pred_kvarh=pred_in["kvarh"],
                actual_cos_phi=float(actual.cos_phi), pred_cos_phi=float(pred.cos_phi),
                actual_max_s_kva=actual_in["max_s_kva"], pred_max_s_kva=pred_in["max_s_kva"],
                actual_depassement_alert=actual.depassement_alert, pred_depassement_alert=pred.depassement_alert,
                kwh_error_pct=100 * (pred_in["kwh"] / actual_in["kwh"] - 1),
                cos_phi_error=float(pred.cos_phi - actual.cos_phi), pf_steps_error=pred.pf_steps - actual.pf_steps,
                actual_bill_tnd=float(actual.total), pred_bill_tnd=float(pred.total),
                error_tnd=float(err), abs_error_tnd=abs(float(err)),
                error_pct=100 * float(err / actual.total), abs_error_pct=abs(100 * float(err / actual.total)),
            )
            for code in ("pf_adjustment", "surtaxe"):
                row[f"error_{code}_tnd"] = float(pred.amount(code) - actual.amount(code))
            row["error_tva_tnd"] = float(
                pred.amount("tva_consumption") + pred.amount("tva_redevance")
                - actual.amount("tva_consumption") - actual.amount("tva_redevance")
            )
            row["error_energy_tnd"] = float(
                sum(v for k, v in pred.by_code().items() if k.startswith("energy"))
                - sum(v for k, v in actual.by_code().items() if k.startswith("energy"))
            )
            rows.append(row)
    return pd.DataFrame(rows), unavailable


def summarize(table: pd.DataFrame, min_coverage: float = MIN_COVERAGE) -> pd.DataFrame:
    """Per model and split ('all' pools val and test), over months with coverage >= min_coverage only.

    Driver columns explain the bill error: kWh error % (signed mean) and cos phi error (mean, and
    mean absolute number of power-factor steps)."""
    full = table[table.coverage >= min_coverage]
    out = pd.concat([full.assign(split="all"), full]).groupby(["model", "split"]).agg(
        months=("month", "count"),
        mean_error_tnd=("error_tnd", "mean"),
        mae_tnd=("abs_error_tnd", "mean"),
        mean_error_pct=("error_pct", "mean"),
        mape_pct=("abs_error_pct", "mean"),
        max_abs_pct=("abs_error_pct", "max"),
        mean_kwh_error_pct=("kwh_error_pct", "mean"),
        mean_cos_phi_error=("cos_phi_error", "mean"),
        mean_abs_pf_steps_error=("pf_steps_error", lambda x: x.abs().mean()),
    )
    return out.reset_index().sort_values(["split", "mape_pct"]).reset_index(drop=True)


def partial_months(table: pd.DataFrame, min_coverage: float = MIN_COVERAGE) -> pd.DataFrame:
    """Months below the coverage threshold, one row per split and month (same days for every model)."""
    part = table[table.coverage < min_coverage]
    return part.drop_duplicates(["split", "month"])[["split", "month", "days_covered", "days_in_month", "coverage"]]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--run-dir", type=Path, action="append", default=None,
                    help="repeatable; default: every run under data/predictions/runs, pooled")
    ap.add_argument("--out", type=Path, default=ROOT / "reports" / "DELTA_FACTURE.csv")
    ap.add_argument("--tariff", type=Path, default=None)
    ap.add_argument("--mode", choices=("uniform", "time_of_use"), default="uniform")
    args = ap.parse_args(argv)
    run_dirs = args.run_dir or all_run_dirs(ROOT / "data" / "predictions" / "runs")
    table, unavailable = delta_facture(run_dirs, load_tariff(args.tariff), args.mode)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    table.round(6).to_csv(args.out, index=False)
    print(f"{len(table)} rows -> {args.out}")
    print(f"headline: months with coverage >= {MIN_COVERAGE:.0%}")
    print(summarize(table).round(3).to_string(index=False))
    print("partial months (excluded from the headline, kept in the CSV):")
    print(partial_months(table).round(3).to_string(index=False))
    for model, why in unavailable.items():
        print(f"UNAVAILABLE {model}: {why}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
