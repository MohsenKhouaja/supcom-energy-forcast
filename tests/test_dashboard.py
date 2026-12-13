"""Dashboard smoke test: every page renders, with the real local data and with none at all."""

import shutil
import sys
import types
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

from smartgrid.billing.delta_facture import delta_facture  # noqa: E402
from smartgrid.dashboard import data, glossary, logic, page_monthly  # noqa: E402
from smartgrid.evaluation.metrics import evaluate  # noqa: E402

APP = str(REPO / "src" / "smartgrid" / "dashboard" / "app.py")
PAGES = ["History", "Monthly view", "Benchmark arena", "Compare models", "Financial", "Alerts"]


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
    for model in ("SeasonalNaiveDaily", "XGBoost", "GRU", "TCN_v2", "Transformer", "SVR"):
        for split, first in (("val", "2025-02-01"), ("test", "2025-07-01")):
            _write_predictions(run, model, split, pd.date_range(first, periods=3, freq="1D"),
                               scored=model != "SVR")


def _write_predictions(run: Path, model: str, split: str, origins, scored=True, scale=1.0) -> None:
    n = len(origins)
    frame = {"model": model, "split": split, "origin_timestamp": origins,
             "target_start": origins + pd.Timedelta(minutes=15), "is_scored": [scored] * n,
             "exclusion_reason": ""}
    for channel in ("dEa", "dEr", "P_avg", "S_avg"):
        frame[f"true_{channel}"] = [np.linspace(10, 100, 96)] * n
        frame[f"pred_{channel}"] = [np.linspace(12, 90, 96) * scale if scored else np.full(96, np.nan)] * n
    pd.DataFrame(frame).to_parquet(run / f"{model}_{split}.parquet")


def test_every_page_draws_its_charts_and_explanations(tmp_path, monkeypatch):
    _synthetic_root(tmp_path)
    monkeypatch.setenv("SMARTGRID_ROOT", str(tmp_path))
    at = AppTest.from_file(APP, default_timeout=120).run()
    charts = {"History": 5, "Monthly view": 3, "Benchmark arena": 3, "Compare models": 4, "Financial": 1,
              "Alerts": 2}
    for name in PAGES:
        at.sidebar.radio(key="page").set_value(name).run()
        assert not at.exception, (name, [e.value for e in at.exception])
        labels = [e.label for e in at.expander]
        assert "What is on this page" in labels and "Glossary" in labels, name
        assert len(at.get("plotly_chart")) == charts[name], name
        assert sum(c.value.startswith("**How to read this:**") for c in at.caption) == charts[name], name
        controls = [*at.selectbox, *at.multiselect, *at.radio, *at.checkbox, *at.select_slider, *at.date_input,
                    *at.toggle]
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


# ---- monthly view and comparison -------------------------------------------------------------

def test_window_statistics_reproduce_the_benchmark_harness():
    rng = np.random.default_rng(0)
    truth = rng.uniform(1, 50, size=(7, 96, 4))
    pred = truth + rng.normal(0, 3, size=truth.shape)
    expected = {r["channel"]: r for r in evaluate(truth, pred, input_space="physical")}
    for i, channel in enumerate(("dEa", "dEr", "P_avg", "S_avg")):
        stats = logic.window_stats(truth[:, :, i], pred[:, :, i], truth[:, :, 3], pred[:, :, 3])
        stats["group"] = [0, 0, 0, 1, 1, 1, 1]
        whole = logic.aggregate_stats(stats.assign(model="m"), "model").iloc[0]
        for mine, theirs in (("wape", "wape_pct"), ("mae", "mae"), ("rmse", "rmse"), ("r2", "r2"),
                             ("pde_s", "pde_s_pct")):
            assert whole[mine] == pytest.approx(expected[channel][theirs], rel=1e-9), (channel, mine)
        assert whole["windows"] == 7
        assert logic.aggregate_stats(stats, "group")["windows"].tolist() == [3, 4]
    assert whole["peak_ratio"] == pytest.approx(pred[:, :, 3].max(axis=1).mean() / truth[:, :, 3].max(axis=1).mean())


def test_month_overview_totals_cos_phi_and_changes():
    ts = pd.DatetimeIndex(["2024-03-01", "2025-02-01", "2025-03-01", "2025-03-02"])
    df = pd.DataFrame({"timestamp": ts, "dEa": [100.0, 40.0, 30.0, 30.0], "dEr": [0.0, 0.0, 80.0, 999.0],
                       "S_avg": [10.0, 20.0, 30.0, 25.0], "is_imputed": [False, False, False, True]})
    out = logic.month_overview(df).set_index("month")
    assert out.loc["2025-03", "kwh"] == 60.0 and out.loc["2025-03", "peak_s_kva"] == 30.0
    assert out.loc["2025-03", "cos_phi"] == pytest.approx(30 / np.hypot(30, 80))  # the imputed row is left out
    assert out.loc["2025-03", "kwh_vs_prev_pct"] == pytest.approx(50.0)
    assert out.loc["2025-03", "kwh_vs_year_pct"] == pytest.approx(-40.0)
    assert np.isnan(out.loc["2025-02", "kwh_vs_prev_pct"])  # January is missing: no comparison with March 2024


def test_pairing_day_ahead_basis_and_head_to_head():
    def rows(model, origins):
        return pd.DataFrame({"model": model, "split": "val", "origin": pd.DatetimeIndex(origins)})

    stats = pd.concat([rows("SeasonalNaiveDaily", ["2025-01-01 00:00", "2025-01-01 00:15", "2025-01-02 00:00"]),
                       rows("GRU", ["2025-01-01 00:00", "2025-01-01 00:15", "2025-01-05 00:00"])])
    paired, unpaired = logic.pair_with_reference(stats)
    assert unpaired == [] and len(paired[paired.model == "GRU"]) == 2  # 5 Jan is not scored by the reference
    night = logic.midnight_common(stats)
    assert night["origin"].dt.day.tolist() == [1, 1]
    monthly = pd.DataFrame({"model": ["A", "B", "A", "B", "A"], "month": ["1", "1", "2", "2", "3"],
                            "wape": [5.0, 6.0, 9.0, 7.0, 1.0], "peak_ratio": [1.05, 0.9, 1.3, 0.9, 1.0]})
    assert logic.pairwise(monthly, "A", "B", "wape")["winner"].tolist() == ["A", "B"]  # month 3 has no B
    assert logic.pairwise(monthly, "A", "B", "peak_ratio")["winner"].tolist() == ["A", "B"]  # closest to 1


def test_day_ahead_tiling_leaves_gaps_and_marks_non_working_spans():
    origins = pd.DatetimeIndex(["2025-03-01", "2025-03-03"])
    series = logic.day_ahead_series(origins, np.ones((2, 96)))
    assert series.index[0] == pd.Timestamp("2025-03-01 00:15") and series.index[95] == pd.Timestamp("2025-03-02")
    grid = logic.month_grid("2025-03")
    daily = logic.bin_series(series.reindex(grid), "Daily", total=True)
    assert daily.iloc[0] == 96 and np.isnan(daily.iloc[1]) and daily.iloc[2] == 96  # a gap, not a zero
    flags = pd.Series([True, True, False, True], index=pd.date_range("2025-03-01", periods=4))
    assert logic.spans(flags) == [(flags.index[0], flags.index[2]), (flags.index[3], pd.Timestamp("2025-03-05"))]


def test_monthly_view_energy_equals_the_bill_computation(tmp_path):
    run = tmp_path / "20250101T000000Z_synthetic"
    run.mkdir()
    _write_predictions(run, "SeasonalNaiveDaily", "val", pd.date_range("2025-02-01", periods=5, freq="1D"))
    _write_predictions(run, "GRU", "val", pd.date_range("2025-02-02", periods=6, freq="1D"), scale=1.1)
    bill, _ = delta_facture([run])
    files = {(m, "val"): run / f"{m}_val.parquet" for m in ("SeasonalNaiveDaily", "GRU")}
    key = data.files_key(files)
    night = logic.midnight_common(data.load_stats(key, "S_avg"))
    days = pd.DatetimeIndex(sorted(night["origin"].unique()))
    series = {m: w for (m, _), w in data.load_day_ahead_windows(key, "dEa").items()}
    table = page_monthly.model_month_table(series, days, "dEa").set_index("model")
    for row in bill.itertuples():
        assert len(days) == row.days_covered == 4
        assert table.loc[row.model, "kwh_forecast"] == pytest.approx(row.pred_kwh)
        assert table.loc[row.model, "kwh_measured"] == pytest.approx(row.actual_kwh)
        assert table.loc[row.model, "max_s_forecast"] == pytest.approx(row.pred_max_s_kva)


def test_report_parser_reads_the_paired_tables():
    ref = logic.parse_report((REPO / "reports" / "FORECAST_DL.md").read_text(encoding="utf-8"))
    assert ref[("val", "RandomForest", "wape:dEa")] == 14.795
    assert ref[("test", "GRU", "wape:S_avg")] == 15.748
    assert ref[("val", "GRU_peak", "pde_s")] == 11.813
    assert ref[("val", "SeasonalNaiveDaily", "pde_s")] == 16.538
    assert ("val", "SVR", "wape:dEa") not in ref


def test_every_month_of_the_monthly_view_opens(tmp_path, monkeypatch):
    _synthetic_root(tmp_path)
    monkeypatch.setenv("SMARTGRID_ROOT", str(tmp_path))
    at = AppTest.from_file(APP, default_timeout=120).run()
    at.sidebar.radio(key="page").set_value("Monthly view").run()
    assert at.selectbox(key="mv_month").options == ["Feb 2025 (validation)", "Jul 2025 (test)"]
    for i in range(2):
        at.selectbox(key="mv_month").select_index(i).run()
        assert not at.exception, [e.value for e in at.exception]
    at.sidebar.radio(key="page").set_value("Compare models").run()
    for split in ("val", "test", "both"):
        for basis in ("paired", "daily"):
            at.radio(key="cm_split").set_value(split)
            at.radio(key="cm_basis").set_value(basis).run()
            assert not at.exception, (split, basis, [e.value for e in at.exception])
    assert not any("SVR" in str(d.value) for d in at.dataframe)  # never ranked as a number


def test_non_working_days_use_the_project_calendar(monkeypatch):
    fake = types.ModuleType("holidays")
    days = {f"{d}": "Eid al-Fitr" for d in ("2023-04-21", "2024-04-10", "2025-03-31", "2026-03-20")}
    days["2025-03-20"] = "Independence Day"
    fake.country_holidays = lambda *a, **k: {pd.Timestamp(d).date(): name for d, name in days.items()}
    try:
        import holidays  # noqa: F401
    except ImportError:  # not installed everywhere; the real package is used where it is
        monkeypatch.setitem(sys.modules, "holidays", fake)
    flags = data.non_working_days(REPO, pd.date_range("2025-03-17", "2025-03-23"))
    assert flags.tolist() == [False, False, False, True, False, True, True]


def test_real_predictions_reproduce_the_report():
    """Runs where the real predictions are (the VM); skipped elsewhere."""
    files = data.prediction_files(REPO)
    if not {("SeasonalNaiveDaily", "val"), ("SeasonalNaiveDaily", "test")} <= set(files):
        pytest.skip("daily seasonal-naive predictions are not available here")
    text = (REPO / "reports" / "FORECAST_DL.md").read_text(encoding="utf-8")
    for channel in ("dEa", "dEr", "P_avg", "S_avg"):
        paired, _ = logic.pair_with_reference(data.load_stats(data.files_key(files), channel))
        result = logic.check_against_report(logic.aggregate_stats(paired, ["model", "split"]),
                                            logic.parse_report(text), channel)
        assert len(result) and result["matches"].all(), result[~result["matches"]].to_string()


def test_a_window_counts_in_the_month_it_forecasts(tmp_path):
    _write_predictions(tmp_path, "GRU", "val", pd.DatetimeIndex(["2024-08-31 23:45", "2024-09-01 00:00"]))
    stats = data.load_stats(data.files_key({("GRU", "val"): tmp_path / "GRU_val.parquet"}), "S_avg")
    assert stats["month"].tolist() == ["2024-09", "2024-09"]
