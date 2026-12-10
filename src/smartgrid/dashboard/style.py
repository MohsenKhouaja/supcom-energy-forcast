"""Shared plotly styling that stays readable in the light and dark themes.

No text colour is set here: Streamlit's chart theme colours titles, axis labels, ticks and legends to match
the viewer's theme. Grid and axis lines are translucent grey so they work on both backgrounds.
"""

from __future__ import annotations

import plotly.graph_objects as go
import streamlit as st

# Fixed colours chosen to be visible on both backgrounds. They do not depend on detecting the theme, which
# Streamlit does not report reliably on the first load.
MEASURED = "#0fa3b1"   # measured data (never a model)
REFERENCE = "#999999"  # limit and target lines
IMPUTED = "#e34948"    # gap-filled data, always drawn with this colour
WARNING = "#e34948"    # a value past its limit


def finish(fig: go.Figure, height: int = 380, legend: bool = True, hover: str = "x unified") -> go.Figure:
    fig.update_layout(
        height=height, margin=dict(l=10, r=10, t=60 if legend else 30, b=10), showlegend=legend,
        legend=dict(orientation="h", yanchor="bottom", y=1.06, x=0, title_text=""),
        hovermode=hover, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
    )
    fig.update_xaxes(showgrid=False, linecolor="rgba(128,128,128,0.6)", automargin=True)
    fig.update_yaxes(gridcolor="rgba(128,128,128,0.25)", zeroline=False, automargin=True)
    return fig


def show(fig: go.Figure, how_to_read: str) -> None:
    """Draw a chart with its 'How to read this' caption underneath."""
    st.plotly_chart(fig, width="stretch", theme="streamlit")
    st.caption(f"**How to read this:** {how_to_read}")
