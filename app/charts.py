from __future__ import annotations

from collections.abc import Sequence

import plotly.graph_objects as go
import streamlit as st

from src.schemas.player import RankedPlayer, SimilarPlayer


def render_value_for_money_map(
    items: Sequence[RankedPlayer | SimilarPlayer],
    score_label: str = "Match Score",
    expanded: bool = False,
    chart_key: str | None = None,
) -> None:
    """Render a Wyscout-styled Value-for-Money scatter plot (Score/Similarity vs Market Value)."""
    priced = [item for item in items if item.player.market_value_eur is not None]
    if len(priced) < 2:
        return

    with st.expander(f"Value-for-Money Map ({score_label} vs Market Value)", expanded=expanded):
        st.caption(
            "Top-left quadrant highlights high-scoring, lower-cost targets. "
            "Players without a known market value are excluded from this chart (never plotted as €0)."
        )
        mv_vals = [item.player.market_value_eur / 1_000_000 for item in priced]  # type: ignore[operator]
        sc_vals = [
            item.compatibility_score if isinstance(item, RankedPlayer) else item.similarity_score
            for item in priced
        ]
        names = [item.player.full_name for item in priced]
        clubs = [item.player.current_club or "N/A" for item in priced]
        ages = [item.player.age if item.player.age is not None else "N/A" for item in priced]

        fig = go.Figure(
            go.Scatter(
                x=mv_vals,
                y=sc_vals,
                mode="markers+text",
                text=names,
                textposition="top center",
                textfont=dict(size=10, color="#D1D5DB", family="Inter, sans-serif"),
                marker=dict(
                    size=10,
                    color="#3B82F6",
                    line=dict(width=1.2, color="#93C5FD"),
                ),
                customdata=list(zip(clubs, ages)),
                hovertemplate=(
                    "<b>%{text}</b> (%{customdata[0]}, Age %{customdata[1]})<br>"
                    "Market Value: €%{x:.1f}M<br>"
                    f"{score_label}: %{{y:.1f}}/100<extra></extra>"
                ),
            )
        )
        fig.update_layout(
            xaxis=dict(
                title="Market Value (€M)",
                gridcolor="#262B33",
                zerolinecolor="#2A303A",
                tickfont=dict(color="#9CA3AF", family="IBM Plex Mono, monospace"),
            ),
            yaxis=dict(
                title=f"{score_label} (0–100)",
                gridcolor="#262B33",
                zerolinecolor="#2A303A",
                tickfont=dict(color="#9CA3AF", family="IBM Plex Mono, monospace"),
            ),
            paper_bgcolor="#1A1D22",
            plot_bgcolor="#1A1D22",
            font=dict(color="#ECEEF2", family="Inter, sans-serif"),
            margin=dict(l=45, r=25, t=20, b=45),
            height=340,
        )
        st.plotly_chart(fig, width="stretch", key=chart_key)
