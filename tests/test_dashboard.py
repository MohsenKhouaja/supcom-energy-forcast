"""Dashboard smoke test: every page renders, with the real local data and with none at all."""

import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

from smartgrid.dashboard import glossary, logic  # noqa: E402

APP = str(REPO / "src" / "smartgrid" / "dashboard" / "app.py")
PAGES = ["History", "Benchmark arena", "Financial", "Alerts"]


def _visit_every_page():
    at = AppTest.from_file(APP, default_timeout=120).run()
    assert not at.exception, [e.value for e in at.exception]
    for name in PAGES:
        at.sidebar.radio(key="page").set_value(name).run()
        assert not at.exception, (name, [e.value for e in at.exception])
        assert at.header, name  # each page draws its title
    return at


def test_every_page_loads_with_local_data():
    _visit_every_page()


def test_every_page_loads_with_no_data_at_all(tmp_path, monkeypatch):
    monkeypatch.setenv("SMARTGRID_ROOT", str(tmp_path))
    at = _visit_every_page()
    at.sidebar.radio(key="page").set_value("History").run()
    assert any("not found" in i.value for i in at.info)


def _synthetic_root(root: Path) -> None:
    """Small made-up meter and forecast files (plus the committed reports) so every chart is actually drawn."""
    (root / "reports").mkdir()
    for name in ("benchmark.csv", "DELTA_FACTURE.csv"):
        shutil.copy(REPO / "reports" / name, root / "reports" / name)
    ts = pd.date_range("2025-01-01", periods=96 * 40, freq="15min")
    dea = 10 + 5 * np.sin(np.arange(len(ts)) * 2 * np.pi / 96)
    dea_r = np.where(ts.month == 1, 8.0, 2.0)  # January has a low power factor
    (root / "data" / "processed").mkdir(parents=True)
    pd.DataFrame({"timestamp": ts, "dEa": dea, "dEr": dea_r, "P_avg": 4 * dea, "S_avg": 4 * np.hypot(dea, dea_r),
                  "PF": 0.9, "is_imputed": np.arange(len(ts)) % 500 < 20}).to_parquet(root / "data" / "processed" / "em_virtual.parquet")
    run = root / "data" / "predictions" / "runs" / "20250101T000000Z_synthetic"
    run.mkdir(parents=True)
    origins = pd.date_range("2025-02-01", periods=3, freq="1D")
    for model in ("SeasonalNaiveDaily", "XGBoost", "GRU", "TCN_v2", "Transformer"):
        for split in ("val", "test"):
            frame = {"origin_timestamp": origins, "target_start": origins + pd.Timedelta(minutes=15),
                     "is_scored": [True] * 3}
            for channel in ("dEa", "dEr", "P_avg", "S_avg"):
                frame[f"true_{channel}"] = [np.linspace(10, 100, 96)] * 3
                frame[f"pred_{channel}"] = [np.linspace(12, 90, 96)] * 3
            pd.DataFrame(frame).to_parquet(run / f"{model}_{split}.parquet")


def test_every_page_draws_its_charts_and_explanations(tmp_path, monkeypatch):
    _synthetic_root(tmp_path)
    monkeypatch.setenv("SMARTGRID_ROOT", str(tmp_path))
    at = AppTest.from_file(APP, default_timeout=120).run()
    charts = {"History": 4, "Benchmark arena": 3, "Financial": 1, "Alerts": 2}
    for name in PAGES:
        at.sidebar.radio(key="page").set_value(name).run()
        assert not at.exception, (name, [e.value for e in at.exception])
        labels = [e.label for e in at.expander]
        assert "What is on this page" in labels and "Glossary" in labels, name
        assert len(at.get("plotly_chart")) == charts[name], name
        assert sum(c.value.startswith("**How to read this:**") for c in at.caption) == charts[name], name
        controls = [*at.selectbox, *at.multiselect, *at.radio, *at.checkbox, *at.select_slider, *at.date_input]
        assert all(c.help for c in controls), (name, [c.label for c in controls if not c.help])


def test_glossary_covers_every_term_the_pages_name():
    assert all(k in glossary.TERMS for _, keys in glossary.PAGE_INFO.values() for k in keys)
    assert set(glossary.PAGE_INFO) == set(PAGES)


def test_one_colour_per_model_family():
    assert logic.model_colour("RandomForest") == logic.model_colour("XGBoost") == logic.model_colour("SVR")
    assert logic.model_colour("Persistence") == logic.model_colour("SeasonalNaiveWeekly")
    assert len({logic.model_colour(m) for m in ("Persistence", "XGBoost", "GRU", "TCN", "Transformer")}) == 5
    assert logic.forecast_label("GRU") == "Forecast: GRU, recurrent network"


def test_failed_fit_is_labelled_not_zero():
    raw = pd.DataFrame({
        "model": ["SVR", "XGBoost"], "split": ["val", "val"], "channel": ["dEa", "dEa"], "run_id": ["r" * 20] * 2,
        "n_scored_windows": [0, 100], "fit_seconds": [1800.25, 12.0], "n_parameters": [0, 500],
        "mae": [np.nan, 2.0], "wape_pct": [np.nan, 10.0],
    })
    out = logic.prepare_benchmark(raw).set_index("model")
    assert out.loc["SVR", "status"] == "exceeded 30-minute budget" and out.loc["XGBoost", "status"] == "ok"
    assert np.isnan(out.loc["SVR", "n_parameters"]) and out.loc["XGBoost", "n_parameters"] == 500


def test_power_factor_ignores_imputed_rows_and_coverage_flags_partial_months():
    ts = pd.date_range("2025-01-01", periods=8, freq="15min")
    df = pd.DataFrame({"timestamp": ts, "dEa": [10.0] * 4 + [1.0] * 4, "dEr": [0.0] * 4 + [50.0] * 4,
                       "is_imputed": [False] * 4 + [True] * 4})
    month = logic.cos_phi_table(df, "M")
    assert month["cos_phi"].iloc[0] == 1.0 and not month["below_threshold"].iloc[0]  # imputed 50 kvarh ignored
    delta = pd.DataFrame({"days_covered": [28, 31], "days_in_month": [31, 31]})
    assert logic.with_coverage(delta)["under_95"].tolist() == [True, False]


def test_families_and_variant_labels():
    assert [logic.family_of(m) for m in ("Persistence", "RandomForest", "SVR", "GRU", "TCN", "Transformer")] == [
        "baseline", "classical ML", "classical ML", "recurrent", "convolutional", "attention"]
    assert logic.family_of("GRU_v2") == "recurrent" and logic.family_of("TCN_peak") == "convolutional"
    assert logic.display_name("GRU_v2") == "GRU (longer training)"
    assert logic.display_name("GRU_peak") == "GRU (peak-aware loss)" and logic.display_name("XGBoost") == "XGBoost"
    assert logic.model_colour("GRU_v2") == logic.model_colour("GRU") and logic.model_dash("GRU_peak") == "dot"
    assert logic.sort_models(["TCN_v2", "GRU_peak", "GRU", "XGBoost", "Mystery"]) == [
        "XGBoost", "GRU", "GRU_peak", "TCN_v2", "Mystery"]
    raw = pd.DataFrame({"model": ["GRU_v2"], "split": ["val"], "channel": ["dEa"], "run_id": ["r" * 20],
                        "n_scored_windows": [10], "fit_seconds": [5.0], "wape_pct": [12.0]})
    prepared = logic.prepare_benchmark(raw)
    assert prepared["model_label"].iloc[0] == "GRU (longer training)" and prepared["family"].iloc[0] == "recurrent"


def test_peak_shrinkage_uses_the_paired_windows_and_missing_models_do_not_break_it():
    origins = pd.date_range("2025-01-01", periods=4, freq="1D")
    maxima = {
        ("SeasonalNaiveDaily", "val"): pd.DataFrame({"origin": origins, "pred_max": [10.0] * 4, "true_max": [10.0] * 4}),
        # the model scored one extra window (a huge one) that the reference could not score: it must not count
        ("GRU", "val"): pd.DataFrame({"origin": origins[:3].append(pd.DatetimeIndex(["2025-02-01"])),
                                      "pred_max": [5.0, 5.0, 5.0, 999.0], "true_max": [10.0, 10.0, 10.0, 10.0]}),
    }
    out = logic.peak_shrinkage(maxima).set_index("model")
    assert out.loc["SeasonalNaiveDaily", "ratio"] == 1.0
    assert out.loc["GRU", "ratio"] == 0.5 and out.loc["GRU", "windows"] == 3
    assert logic.peak_shrinkage({}).empty


def test_best_model_per_month_by_absolute_bill_error():
    delta = pd.DataFrame({
        "model": ["A", "B", "C", "A", "B"], "split": ["val"] * 5,
        "month": ["2025-03"] * 3 + ["2025-04"] * 2,
        "abs_error_tnd": [30.0, 10.0, 20.0, 5.0, np.nan], "error_tnd": [30.0, -10.0, 20.0, 5.0, np.nan],
        "abs_error_pct": [3.0, 1.0, 2.0, 0.5, np.nan], "error_pct": [3.0, -1.0, 2.0, 0.5, np.nan],
        "under_95": [False] * 3 + [True] * 2,
    })
    best = logic.best_model_per_month(delta).set_index("month")
    assert best.loc["2025-03", "best_model"] == "B" and best.loc["2025-03", "runner_up"] == "C"
    assert best.loc["2025-04", "best_model"] == "A" and bool(best.loc["2025-04", "partial"])
    assert logic.best_model_per_month(None).empty
