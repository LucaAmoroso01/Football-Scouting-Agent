import html

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from app.charts import render_value_for_money_map
from app.labels import (
    format_constraint,
    format_market_value,
    format_metric,
    format_percentile,
)
from configs.settings import settings
from src.data_access.db import SessionLocal
from src.engine.eligibility import CandidateRecord
from src.schemas.scouting_request import HardConstraints
from src.services.scouting_service import ScoutingService

TRACE_COLORS = [
    ("#3B82F6", "rgba(59, 130, 246, 0.16)"),   # Steel Blue
    ("#22C55E", "rgba(34, 197, 94, 0.14)"),    # Muted Green
    ("#F59E0B", "rgba(245, 158, 11, 0.14)"),   # Warm Amber
    ("#A855F7", "rgba(168, 85, 247, 0.14)"),   # Muted Violet
]


def _player_option_label(cand: CandidateRecord) -> str:
    p = cand.player
    role = p.detailed_position or p.primary_position
    club = p.current_club or "Unknown Club"
    age = f"{p.age}" if p.age is not None else "N/A"
    return f"{p.full_name}  ({club} · {role} · Age {age})"


def _compute_cohort_metric_percentiles(
    cohort: list[CandidateRecord],
    metric_attrs: list[tuple[str, str]],
) -> dict[int, dict[str, float]]:
    """Compute cohort-relative 0–100 percentiles for raw per-90' metrics when <3 composite percentiles exist."""
    df_rows = []
    for c in cohort:
        row = {"player_id": c.player.player_id}
        for attr, _ in metric_attrs:
            row[attr] = getattr(c.metrics, attr, None)
        df_rows.append(row)

    df = pd.DataFrame(df_rows).set_index("player_id")
    pct_by_player: dict[int, dict[str, float]] = {c.player.player_id: {} for c in cohort}
    for attr, label in metric_attrs:
        if attr in df.columns and df[attr].notna().sum() >= 2:
            ranks = df[attr].rank(pct=True, na_option="keep") * 100.0
            for pid, val in ranks.items():
                if pd.notna(val):
                    pct_by_player[int(pid)][label] = round(float(val), 1)
    return pct_by_player


def _build_radar_chart(
    selected: list[CandidateRecord],
    all_candidates: list[CandidateRecord],
) -> go.Figure:
    """Build a Wyscout-styled Plotly polar radar chart comparing 2–4 players on 0–100 percentiles."""
    # Gather union of populated composite percentiles across selected players
    composite_keys: list[str] = []
    for c in selected:
        for k in c.metrics.percentiles:
            if k not in composite_keys:
                composite_keys.append(k)

    # Build axis -> {player_id: value}
    axes: list[str] = []
    values_by_player: dict[int, list[float | None]] = {c.player.player_id: [] for c in selected}

    if len(composite_keys) >= 3:
        for k in composite_keys:
            axes.append(format_percentile(k))
            for c in selected:
                values_by_player[c.player.player_id].append(c.metrics.percentiles.get(k))
    else:
        # Enrich radar axes with cohort percentiles of available per-90' metrics for a clean >=3-axis polygon
        ref_pos = selected[0].player.primary_position
        cohort = [c for c in all_candidates if c.player.primary_position == ref_pos]
        extra_metrics = [
            ("goals_p90", "Goals / 90 (Pct)"),
            ("assists_p90", "Assists / 90 (Pct)"),
            ("tackles_int_p90", "Tkl + Int / 90 (Pct)"),
        ]
        extra_pcts = _compute_cohort_metric_percentiles(cohort, extra_metrics)

        for k in composite_keys:
            axes.append(format_percentile(k))
            for c in selected:
                values_by_player[c.player.player_id].append(c.metrics.percentiles.get(k))

        for _, label in extra_metrics:
            if any(label in extra_pcts.get(c.player.player_id, {}) for c in selected):
                axes.append(label)
                for c in selected:
                    values_by_player[c.player.player_id].append(
                        extra_pcts.get(c.player.player_id, {}).get(label)
                    )

    fig = go.Figure()
    if not axes:
        return fig

    closed_axes = axes + [axes[0]]
    for idx, cand in enumerate(selected):
        line_color, fill_color = TRACE_COLORS[idx % len(TRACE_COLORS)]
        vals = values_by_player[cand.player.player_id]
        # Replace None with None in plotly (connectgaps=False) — never fabricate 0
        closed_vals = vals + [vals[0]]
        fig.add_trace(
            go.Scatterpolar(
                r=closed_vals,
                theta=closed_axes,
                fill="toself",
                fillcolor=fill_color,
                line=dict(color=line_color, width=2),
                marker=dict(size=5, color=line_color),
                name=f"{cand.player.full_name} ({cand.player.current_club or 'N/A'})",
                connectgaps=False,
                hovertemplate="%{theta}: <b>%{r:.1f}th percentile</b><extra>%{fullData.name}</extra>",
            )
        )

    fig.update_layout(
        polar=dict(
            bgcolor="#1A1D22",
            radialaxis=dict(
                visible=True,
                range=[0, 100],
                tickvals=[20, 40, 60, 80, 100],
                tickfont=dict(size=10, color="#7D8593", family="IBM Plex Mono, monospace"),
                gridcolor="#2A303A",
                linecolor="#2A303A",
            ),
            angularaxis=dict(
                tickfont=dict(size=11, color="#D1D5DB", family="Inter, sans-serif"),
                gridcolor="#2A303A",
                linecolor="#2A303A",
            ),
        ),
        paper_bgcolor="#1A1D22",
        plot_bgcolor="#1A1D22",
        font=dict(color="#ECEEF2", family="Inter, sans-serif"),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=-0.18,
            xanchor="center",
            x=0.5,
            font=dict(size=11, color="#D1D5DB"),
        ),
        margin=dict(l=55, r=55, t=30, b=65),
        height=430,
    )
    return fig


def _render_comparison_table(selected: list[CandidateRecord]) -> None:
    rows = [
        ("Club", [c.player.current_club or "N/A" for c in selected]),
        ("League", [c.player.league or "N/A" for c in selected]),
        ("Role", [c.player.detailed_position or c.player.primary_position for c in selected]),
        ("Age", [str(c.player.age) if c.player.age is not None else "N/A" for c in selected]),
        ("Preferred Foot", [c.player.preferred_foot or "N/A" for c in selected]),
        ("Market Value", [format_market_value(c.player.market_value_eur) for c in selected]),
        ("Minutes Played", [f"{c.metrics.minutes_played:,}" for c in selected]),
        ("Goals (per 90')", [format_metric(c.metrics.goals_p90) for c in selected]),
        ("Assists (per 90')", [format_metric(c.metrics.assists_p90) for c in selected]),
        ("Expected Goals xG (per 90')", [format_metric(c.metrics.xg_p90) for c in selected]),
        ("Expected Assists xAG (per 90')", [format_metric(c.metrics.xag_p90) for c in selected]),
        ("Progressive Passes (per 90')", [format_metric(c.metrics.prg_passes_p90) for c in selected]),
        ("Progressive Carries (per 90')", [format_metric(c.metrics.prg_carries_p90) for c in selected]),
        ("Key Passes (per 90')", [format_metric(c.metrics.key_passes_p90) for c in selected]),
        ("Tackles + Interceptions (per 90')", [format_metric(c.metrics.tackles_int_p90) for c in selected]),
        ("Ball Recoveries (per 90')", [format_metric(c.metrics.recoveries_p90) for c in selected]),
    ]

    # Hide rows where every selected player is N/A to keep the table high-density and clean
    data: list[dict[str, str]] = []
    for metric_label, vals in rows:
        if all(v == "N/A" for v in vals) and metric_label not in {"Market Value", "Preferred Foot"}:
            continue
        row_dict = {"Metric": metric_label}
        for c, v in zip(selected, vals):
            row_dict[c.player.full_name] = v
        data.append(row_dict)

    st.dataframe(pd.DataFrame(data), width="stretch", hide_index=True)


# --- PAGE HEADER ---
st.markdown(
    f'<div class="ws-header">'
    f'  <div>'
    f'    <div class="ws-header-title">Player Comparison & Similarity</div>'
    f'    <div class="ws-header-sub">Multi-player radar analysis and deterministic statistical replacement finder</div>'
    f'  </div>'
    f'  <div class="ws-season-tag">SEASON {html.escape(settings.default_season)}</div>'
    f'</div>',
    unsafe_allow_html=True,
)

with SessionLocal() as session:
    service = ScoutingService(session)
    all_candidates = service.list_candidates(season=settings.default_season)
    avail = service.get_available_filters(season=settings.default_season)

if not all_candidates:
    st.warning("No players available in the database for this season.")
    st.stop()

cand_by_id = {c.player.player_id: c for c in all_candidates}
id_options = [c.player.player_id for c in all_candidates]

tab_sim, tab_h2h = st.tabs(["Similar Players (Replacement Finder)", "Head-to-Head Comparison"])

# =====================================================================
# TAB 1: SIMILAR PLAYERS / REPLACEMENT FINDER
# =====================================================================
with tab_sim:
    st.markdown(
        '<div class="ws-section-title">Select Target Player to Replace or Benchmark</div>',
        unsafe_allow_html=True,
    )

    c_sel, c_k, c_same = st.columns([2.2, 0.7, 1.3])
    with c_sel:
        target_id = st.selectbox(
            "Target Player",
            options=id_options,
            format_func=lambda pid: _player_option_label(cand_by_id[pid]),
            key="sim_target_player",
        )
    with c_k:
        sim_top_k = st.slider("Top K", min_value=3, max_value=20, value=10, key="sim_top_k")
    with c_same:
        st.markdown("<div style='height:0.65rem;'></div>", unsafe_allow_html=True)
        same_pos = st.checkbox("Same position group only", value=True, key="sim_same_pos")
        same_role = st.checkbox("Exact role only (e.g. CM)", value=False, key="sim_same_role")

    # Optional replacement constraints
    with st.expander("Replacement Constraints (Optional)", expanded=True):
        fc1, fc2, fc3, fc4 = st.columns([1.2, 1.2, 1.0, 1.2])
        with fc1:
            sim_age_min, sim_age_max = st.slider("Age Range", 16, 40, (16, 30), key="sim_age")
        with fc2:
            use_sim_budget = st.checkbox("Apply Budget Cap", value=False, key="sim_use_budget")
            sim_budget_eur = None
            sim_inc_missing = True
            if use_sim_budget:
                sim_budget_m = st.slider("Max Budget (€M)", 1, 100, 15, key="sim_budget")
                sim_budget_eur = sim_budget_m * 1_000_000
                sim_inc_missing = st.checkbox("Include unknown value", value=False, key="sim_inc_mv")
        with fc3:
            sim_min_mins = st.number_input(
                "Min. Minutes", min_value=0, max_value=3500, value=settings.min_minutes_threshold, step=90, key="sim_mins"
            )
        with fc4:
            sim_leagues = st.multiselect("Leagues", options=avail["leagues"], placeholder="All leagues", key="sim_leagues")

    constraints = HardConstraints(
        min_age=sim_age_min,
        max_age=sim_age_max,
        max_transfer_budget_eur=sim_budget_eur,
        min_minutes=int(sim_min_mins),
        leagues=sim_leagues,
        include_missing_market_value=sim_inc_missing,
    )

    try:
        with SessionLocal() as session:
            sim_service = ScoutingService(session)
            target_cand, similar_list, sim_diag = sim_service.find_similar_players(
                target_player_id=target_id,
                season=settings.default_season,
                top_k=sim_top_k,
                same_position_group=same_pos,
                same_detailed_position=same_role,
                constraints=constraints,
            )
    except ValueError as exc:
        st.warning(str(exc))
        similar_list = []
        target_cand = cand_by_id[target_id]
        sim_diag = None

    if not similar_list:
        st.info("No similar players match the active replacement constraints.")
        if sim_diag and sim_diag.dropped_by_constraint:
            diag_df = pd.DataFrame(
                [
                    {"Constraint": format_constraint(k), "Players Excluded": v}
                    for k, v in sorted(sim_diag.dropped_by_constraint.items(), key=lambda kv: kv[1], reverse=True)
                ]
            )
            st.dataframe(diag_df, width="stretch", hide_index=True)
    else:
        st.markdown(
            '<div class="ws-section-title">Closest Statistical Matches — Select a row to overlay on radar</div>',
            unsafe_allow_html=True,
        )
        sim_rows = [
            {
                "Rank": s.rank,
                "Player": s.player.full_name,
                "Age": s.player.age,
                "Club": s.player.current_club or "N/A",
                "League": s.player.league or "N/A",
                "Role": s.player.detailed_position or s.player.primary_position,
                "Foot": s.player.preferred_foot or "N/A",
                "Value": format_market_value(s.player.market_value_eur),
                "Minutes": s.metrics.minutes_played,
                "Similarity": s.similarity_score,
            }
            for s in similar_list
        ]

        sim_sel = st.dataframe(
            pd.DataFrame(sim_rows),
            width="stretch",
            hide_index=True,
            on_select="rerun",
            selection_mode="single-row",
            column_config={
                "Rank": st.column_config.NumberColumn(width="small"),
                "Age": st.column_config.NumberColumn(width="small"),
                "Minutes": st.column_config.NumberColumn(format="%d"),
                "Similarity": st.column_config.ProgressColumn(
                    "Similarity (%)",
                    min_value=0.0,
                    max_value=100.0,
                    format="%.1f",
                ),
            },
        )

        sel_rows = sim_sel.selection.rows if sim_sel and sim_sel.selection else []
        chosen_idx = sel_rows[0] if sel_rows and sel_rows[0] < len(similar_list) else 0
        chosen_sim = similar_list[chosen_idx]
        chosen_cand = cand_by_id[chosen_sim.player.player_id]

        render_value_for_money_map(
            similar_list,
            score_label="Similarity (%)",
            expanded=False,
            chart_key=f"sim_vfm_{target_id}",
        )

        st.markdown("<div style='height:0.65rem;'></div>", unsafe_allow_html=True)
        col_radar, col_stats = st.columns([1.1, 1.0], gap="large")
        with col_radar:
            st.markdown(
                f'<div class="ws-section-title">Radar Overlay (0–100 Position Percentiles): {html.escape(target_cand.player.full_name)} vs {html.escape(chosen_cand.player.full_name)}</div>',
                unsafe_allow_html=True,
            )
            st.caption("Scale: 0–100 percentile within the same position group (50 = median, 90 = top 10%). Raw per-90' averages are in the table.")
            fig = _build_radar_chart([target_cand, chosen_cand], all_candidates)
            st.plotly_chart(fig, width="stretch")

        with col_stats:
            st.markdown('<div class="ws-section-title">Side-by-Side Profile & Per-90 Output</div>', unsafe_allow_html=True)
            _render_comparison_table([target_cand, chosen_cand])
            if chosen_sim.warnings:
                notices = "".join(f'<div class="ws-notice">{html.escape(w)}</div>' for w in chosen_sim.warnings)
                st.markdown(notices, unsafe_allow_html=True)

# =====================================================================
# TAB 2: HEAD-TO-HEAD COMPARISON (2 TO 4 PLAYERS)
# =====================================================================
with tab_h2h:
    st.markdown(
        '<div class="ws-section-title">Select 2 to 4 Players to Compare</div>',
        unsafe_allow_html=True,
    )
    default_ids = id_options[:2] if len(id_options) >= 2 else id_options
    selected_ids = st.multiselect(
        "Players",
        options=id_options,
        default=default_ids,
        max_selections=4,
        format_func=lambda pid: _player_option_label(cand_by_id[pid]),
        key="h2h_players",
    )

    if len(selected_ids) < 2:
        st.info("Select at least 2 players to render the radar chart and side-by-side comparison.")
    else:
        selected_cands = [cand_by_id[pid] for pid in selected_ids]
        col_r, col_t = st.columns([1.1, 1.0], gap="large")
        with col_r:
            st.markdown('<div class="ws-section-title">Cohort Percentile Radar (0–100)</div>', unsafe_allow_html=True)
            st.caption("Scale: 0–100 percentile within the same position group (50 = median, 90 = top 10%). Raw per-90' averages are in the table.")
            fig_h2h = _build_radar_chart(selected_cands, all_candidates)
            st.plotly_chart(fig_h2h, width="stretch")
        with col_t:
            st.markdown('<div class="ws-section-title">Profile & Per-90 Comparison</div>', unsafe_allow_html=True)
            _render_comparison_table(selected_cands)

        # Provenance footer
        seen: set[str] = set()
        provs: list[str] = []
        for c in selected_cands:
            for p in c.provenance:
                if p.source_name not in seen:
                    seen.add(p.source_name)
                    provs.append(f"{p.source_name} ({p.last_updated_at.strftime('%Y-%m-%d')})")
        if provs:
            st.markdown(
                f'<div class="ws-provenance">DATA PROVENANCE: {html.escape("  |  ".join(provs))}</div>',
                unsafe_allow_html=True,
            )
