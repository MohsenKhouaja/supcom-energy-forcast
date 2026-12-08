"""Dashboard smoke test: every page renders, with the real local data and with none at all."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

from smartgrid.dashboard import logic  # noqa: E402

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
