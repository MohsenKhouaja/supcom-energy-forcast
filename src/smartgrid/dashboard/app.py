"""SUP'COM smart-grid dashboard (read-only).

Run from the repository root:  streamlit run src/smartgrid/dashboard/app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[2]
if str(SRC) not in sys.path:  # lets `streamlit run` find the package without installing it
    sys.path.insert(0, str(SRC))

import streamlit as st  # noqa: E402

from smartgrid.dashboard import (data, glossary, page_alerts, page_benchmark, page_compare,  # noqa: E402
                                 page_financial, page_history, page_monthly)

PAGES = {
    "History": page_history,
    "Monthly view": page_monthly,
    "Benchmark arena": page_benchmark,
    "Compare models": page_compare,
    "Financial": page_financial,
    "Alerts": page_alerts,
}

SOURCE_NAMES = {
    "EM_VIRTUAL": "Meter readings", "Benchmark": "Model scores",
    "Predictions": "Model forecasts", "ΔFacture": "Bill errors (ΔFacture)",
}


def main() -> None:
    st.set_page_config(page_title="Smart-grid dashboard", page_icon="⚡", layout="wide")
    base = data.root()
    st.sidebar.title("Smart-grid dashboard")
    page = st.sidebar.radio("Choose a page", list(PAGES), key="page",
                            help="History: measured use. Monthly view: one month against the models. "
                                 "Benchmark arena: model accuracy. Compare models: your own comparison. "
                                 "Financial: effect on the bill. Alerts: what needs attention.")
    glossary.sidebar_glossary()
    st.sidebar.caption("Read-only. Data stays on this machine.")
    st.sidebar.markdown("**Data files** (✅ found · ⚪ missing)")
    for name, path in data.source_paths(base).items():
        st.sidebar.markdown(f"{'✅' if path.exists() else '⚪'} {SOURCE_NAMES.get(name, name)}")
    PAGES[page].render(base)


main()
