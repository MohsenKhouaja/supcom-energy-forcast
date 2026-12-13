"""Open every page and every month once, headless, against the local data, and check the numbers.

Run from the repository root:   python src/smartgrid/dashboard/check.py

It reports: exceptions and error boxes per page, how long each page took (first, uncached load), whether
the Compare page maths reproduces reports/FORECAST_DL.md for all four targets, and whether the Monthly view
day-ahead tiling gives the same monthly kWh as reports/DELTA_FACTURE.csv. Exit code 1 if anything failed.
Read-only; it does not touch a running server.
"""

from __future__ import annotations

import logging
import sys
import time
from pathlib import Path

SRC = Path(__file__).resolve().parents[2]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

APP = str(Path(__file__).with_name("app.py"))
PAGES = ["History", "Monthly view", "Benchmark arena", "Compare models", "Financial", "Alerts"]
CHANNELS = ("dEa", "dEr", "P_avg", "S_avg")


def open_pages(problems: list) -> None:
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(APP, default_timeout=600).run()

    def look(where: str, started: float) -> None:
        errors = [e.value for e in at.exception]
        print(f"  {where:<40} {time.time() - started:6.1f} s  {'EXCEPTION' if errors else 'ok'}")
        problems.extend(f"{where}: {e}" for e in errors)
        for box in at.error:
            print(f"      error box: {box.value}")

    for page in PAGES:
        started = time.time()
        at.sidebar.radio(key="page").set_value(page).run()
        look(page, started)
        if page == "Monthly view" and any(s.key == "mv_month" for s in at.selectbox):
            for i, label in enumerate(at.selectbox(key="mv_month").options):
                started = time.time()
                at.selectbox(key="mv_month").select_index(i).run()
                look(f"Monthly view, {label}", started)
            for i, label in enumerate(at.selectbox(key="mv_target").options):
                started = time.time()
                at.selectbox(key="mv_target").select_index(i).run()
                look(f"Monthly view, target {CHANNELS[i]}", started)
        if page == "Compare models" and any(r.key == "cm_split" for r in at.radio):
            for split in ("val", "test", "both"):
                for basis in ("paired", "daily"):
                    started = time.time()
                    at.radio(key="cm_split").set_value(split)
                    at.radio(key="cm_basis").set_value(basis).run()
                    look(f"Compare models, {split}, {basis}", started)


def check_numbers(problems: list) -> None:
    import numpy as np

    from smartgrid.dashboard import data, logic

    base = data.root()
    files = data.prediction_files(base)
    if not files:
        print("  no prediction files: numbers not checked")
        return
    key = data.files_key(files)
    text = data.report_text(base)
    for channel in CHANNELS:
        stats = data.load_stats(key, channel)
        paired, unpaired = logic.pair_with_reference(stats)
        if unpaired or text is None:
            print(f"  FORECAST_DL.md {channel}: NOT CHECKED (no daily seasonal-naive predictions or no report)")
            continue
        result = logic.check_against_report(logic.aggregate_stats(paired, ["model", "split"]),
                                            logic.parse_report(text), channel)
        wrong = result[~result["matches"]]
        print(f"  FORECAST_DL.md {channel}: {len(result) - len(wrong)}/{len(result)} values match")
        if len(wrong):
            print(wrong.to_string(index=False))
            problems.append(f"{len(wrong)} {channel} values differ from FORECAST_DL.md")

    bill = data.load_delta(base)
    if bill is None:
        print("  DELTA_FACTURE.csv missing: tiling not checked")
        return
    night = logic.midnight_common(data.load_stats(key, "S_avg"))
    windows = data.load_day_ahead_windows(key, "dEa")
    compared, wrong = 0, []
    for row in bill.itertuples():
        if (row.model, row.split) not in windows:
            continue
        origins, arrays = windows[(row.model, row.split)]
        days = night.loc[(night["model"] == row.model) & (night["split"] == row.split)
                         & (night["month"] == row.month), "origin"]
        take = origins.get_indexer(days)
        kwh = float(arrays["pred_dEa"][take[take >= 0]].sum())
        compared += 1
        if len(days) != row.days_covered or not np.isclose(kwh, row.pred_kwh, rtol=0, atol=0.01):
            wrong.append(f"{row.model} {row.month}: {kwh:.3f} vs {row.pred_kwh:.3f} kWh, "
                         f"{len(days)} vs {row.days_covered} days")
    print(f"  DELTA_FACTURE.csv monthly forecast kWh: {compared - len(wrong)}/{compared} rows match")
    if wrong:
        print("    " + "\n    ".join(wrong[:10]))
        problems.append(f"{len(wrong)} monthly kWh values differ from DELTA_FACTURE.csv")


def main() -> int:
    sys.stdout.reconfigure(errors="replace")  # a Windows console cannot print every character (Δ)
    logging.getLogger("streamlit").setLevel(logging.ERROR)
    from smartgrid.dashboard import data

    print("Data files:")
    for name, path in data.source_paths(data.root()).items():
        print(f"  {name:<12} {'found' if path.exists() else 'MISSING'}  {path}")
    problems: list = []
    print("Pages (each time is a first, uncached load unless a page was opened before):")
    open_pages(problems)
    print("Numbers:")
    check_numbers(problems)
    print("RESULT:", "FAILED\n  " + "\n  ".join(problems) if problems else "no exception, no mismatch")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
