"""Shared plotly styling: quiet grid, text in ink (never the series colour), thin marks."""

from __future__ import annotations

import plotly.graph_objects as go

from .logic import INK, MUTED


def finish(fig: go.Figure, height: int = 380, legend: bool = True) -> go.Figure:
    fig.update_layout(
        template="plotly_white", height=height, margin=dict(l=10, r=10, t=40, b=10),
        font=dict(color=INK), showlegend=legend,
        legend=dict(orientation="h", y=1.12, x=0, font=dict(color=MUTED)),
        hovermode="x unified",
    )
    fig.update_xaxes(showgrid=False, linecolor="#d0d0d0")
    fig.update_yaxes(gridcolor="#ececec", zeroline=False)
    return fig
