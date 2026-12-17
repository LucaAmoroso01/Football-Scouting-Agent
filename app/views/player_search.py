import html

import pandas as pd
import streamlit as st
import yaml

from app.charts import render_value_for_money_map
from app.labels import (
    format_attribute,
    format_constraint,
    format_detailed_position,
    format_market_value,
    format_metric,
    format_percentile,
    format_playing_style,
    format_position_group,
)
from configs.settings import settings
from src.data_access.api_provider import TransfermarktAPIProvider
from src.data_access.db import SessionLocal
from src.data_access.repositories import add_player_to_shortlist, list_shortlists
from src.processing.cleaner import normalize_name
from src.schemas.player import RankedPlayer
from src.schemas.scouting_request import (
    HardConstraints,
    ScoutingRequest,
    SoftPreferences,
)
from src.services.scouting_service import ScoutingService


@st.cache_data
def load_style_config() -> tuple[list[str], dict[str, dict]]:
    with open(settings.configs_dir / "playing_styles.yaml", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    attributes = sorted(cfg.get("attribute_to_feature", {}).keys())
    styles = cfg.get("playing_styles", {})
    return attributes, styles


def _percentile_color(value: float) -> str:
    if value >= 80.0:
        return "#22C55E"
    if value >= 60.0:
        return "#3B82F6"
    if value >= 40.0:
        return "#D97706"
    return "#EF4444"


def _render_percentile_bars(percentiles: dict[str, float]) -> None:
    if not percentiles:
        st.caption("No cohort percentiles available for this player.")
        return

    rows_html: list[str] = []
    for feat_key, pct_val in sorted(percentiles.items(), key=lambda kv: kv[1], reverse=True):
        clamped = min(max(pct_val, 0.0), 100.0)
        color = _percentile_color(clamped)
        label = html.escape(format_percentile(feat_key))
        rows_html.append(
            f'<div class="ws-pct-row">'
            f'  <div class="ws-pct-head">'
            f'    <span class="ws-pct-label">{label}</span>'
            f'    <span class="ws-pct-num">{clamped:.1f}</span>'
            f'  </div>'
            f'  <div class="ws-pct-track">'
            f'    <div class="ws-pct-fill" style="width:{clamped:.1f}%; background:{color};"></div>'
            f'  </div>'
            f'</div>'
        )
    st.markdown("".join(rows_html), unsafe_allow_html=True)


def _render_player_detail(r: RankedPlayer) -> None:
    p = r.player
    m = r.metrics

    role_display = p.detailed_position or p.primary_position
    meta_parts = [part for part in [p.current_club, p.league, p.nationality] if part]
    meta_line = " · ".join(meta_parts) if meta_parts else "Club & league unavailable"

    pills = [
        f'<span class="ws-pill ws-pill-pos">{html.escape(role_display)}</span>',
        f'<span class="ws-pill">Age {p.age if p.age is not None else "N/A"}</span>',
        f'<span class="ws-pill">Foot: {html.escape(p.preferred_foot or "N/A")}</span>',
        f'<span class="ws-pill">Value: {html.escape(format_market_value(p.market_value_eur))}</span>',
        f'<span class="ws-pill">Contract: {html.escape(p.contract_expires[:4] if p.contract_expires else "N/A")}</span>',
        f'<span class="ws-pill">{m.minutes_played:,} min</span>',
    ]

    header_html = (
        f'<div class="ws-profile-card">'
        f'  <div class="ws-profile-top">'
        f'    <div>'
        f'      <div class="ws-player-name">{html.escape(p.full_name)}</div>'
        f'      <div class="ws-player-meta">{html.escape(meta_line)}</div>'
        f'      <div class="ws-meta-pills">{"".join(pills)}</div>'
        f'    </div>'
        f'    <div class="ws-score-box">'
        f'      <div class="ws-score-label">Match Score</div>'
        f'      <div class="ws-score-value">{r.compatibility_score:.1f}</div>'
        f'      <div class="ws-score-rank">Rank #{r.rank}</div>'
        f'    </div>'
        f'  </div>'
    )

    notices_html = "".join(
        f'<div class="ws-notice">{html.escape(w)}</div>' for w in r.warnings
    )
    st.markdown(header_html + notices_html + "</div>", unsafe_allow_html=True)

    col_pct, col_right = st.columns([1.05, 1.0], gap="large")

    with col_pct:
        st.markdown('<div class="ws-section-title">Role Cohort Percentiles (0–100)</div>', unsafe_allow_html=True)
        _render_percentile_bars(m.percentiles)

        if r.score_breakdown:
            st.markdown(
                '<div class="ws-section-title" style="margin-top:1.1rem;">Weighted Score Breakdown</div>',
                unsafe_allow_html=True,
            )
            bd_rows = [
                {"Dimension": format_percentile(k), "Weighted Points": v}
                for k, v in sorted(r.score_breakdown.items(), key=lambda kv: kv[1], reverse=True)
            ]
            st.dataframe(
                pd.DataFrame(bd_rows),
                width="stretch",
                hide_index=True,
                column_config={
                    "Weighted Points": st.column_config.NumberColumn(format="%.2f")
                },
            )

    with col_right:
        st.markdown('<div class="ws-section-title">Per-90 Output</div>', unsafe_allow_html=True)
        kpis = [
            ("Goals / 90", format_metric(m.goals_p90)),
            ("Assists / 90", format_metric(m.assists_p90)),
            ("xG / 90", format_metric(m.xg_p90)),
            ("xAG / 90", format_metric(m.xag_p90)),
            ("Prog. Passes / 90", format_metric(m.prg_passes_p90)),
            ("Prog. Carries / 90", format_metric(m.prg_carries_p90)),
            ("Key Passes / 90", format_metric(m.key_passes_p90)),
            ("Tkl + Int / 90", format_metric(m.tackles_int_p90)),
            ("Recoveries / 90", format_metric(m.recoveries_p90)),
        ]
        kpi_cells = "".join(
            f'<div class="ws-kpi-cell">'
            f'  <div class="ws-kpi-label">{label}</div>'
            f'  <div class="ws-kpi-val">{val}</div>'
            f'</div>'
            for label, val in kpis
        )
        st.markdown(f'<div class="ws-kpi-grid">{kpi_cells}</div>', unsafe_allow_html=True)

        if r.provenance:
            prov_str = "  |  ".join(
                f"{src.source_name} ({src.last_updated_at.strftime('%Y-%m-%d')})"
                for src in r.provenance
            )
            st.markdown(
                f'<div class="ws-provenance">DATA PROVENANCE: {html.escape(prov_str)}</div>',
                unsafe_allow_html=True,
            )


# --- PAGE HEADER ---
st.markdown(
    f'<div class="ws-header">'
    f'  <div>'
    f'    <div class="ws-header-title">Player Search</div>'
    f'    <div class="ws-header-sub">Deterministic cohort filtering and role-weighted scouting ranking</div>'
    f'  </div>'
    f'  <div class="ws-season-tag">SEASON {html.escape(settings.default_season)}</div>'
    f'</div>',
    unsafe_allow_html=True,
)

attributes_list, styles_dict = load_style_config()

with SessionLocal() as session:
    service = ScoutingService(session)
    avail = service.get_available_filters(season=settings.default_season)

    # --- SIDEBAR FILTERS ---
    with st.sidebar:
        st.markdown('<div class="ws-sidebar-section">Quick Player Lookup</div>', unsafe_allow_html=True)
        name_query = st.text_input(
            "Search by Player Name",
            placeholder="e.g. Barella, Anguissa, Nyoni...",
            help="Typing a player name searches across all positions and minutes played.",
        ).strip()

        st.markdown('<div class="ws-sidebar-section">Hard Constraints</div>', unsafe_allow_html=True)

        position_group = st.selectbox(
            "Position Group",
            options=["MF", "DF", "FW", "GK"],
            format_func=format_position_group,
        )

        # Show only specific sub-roles belonging to the selected position group
        from src.processing.cleaner import POSITION_MAP

        compatible_roles = [
            role
            for role in avail["detailed_positions"]
            if role not in {"DF", "MF", "FW"} and POSITION_MAP.get(role.upper()) == position_group
        ]
        detailed_options = ["All"] + compatible_roles
        detailed_choice = st.selectbox(
            "Specific Role",
            options=detailed_options,
            format_func=format_detailed_position,
        )
        detailed_position = None if detailed_choice == "All" else detailed_choice

        age_min, age_max = st.slider("Age Range", min_value=16, max_value=40, value=(16, 28))

        use_budget = st.checkbox("Apply Transfer Budget Cap", value=False)
        max_budget_eur = None
        include_missing_mv = False
        if use_budget:
            budget_m = st.slider("Max Budget (€M)", min_value=1, max_value=100, value=20)
            max_budget_eur = budget_m * 1_000_000
            include_missing_mv = st.checkbox("Include players with unknown value", value=False)

        min_minutes = st.number_input(
            "Minimum Minutes Played",
            min_value=0,
            max_value=3500,
            value=settings.min_minutes_threshold,
            step=90,
        )
        selected_leagues = st.multiselect("Leagues", options=avail["leagues"], placeholder="All leagues")

        contract_options = {"Any": None, "2027 (Expiring Soon)": 2027, "2028": 2028, "2029": 2029}
        contract_label = st.selectbox("Contract Expiring By", options=list(contract_options.keys()))
        contract_before_year = contract_options[contract_label]

        top_k = st.slider("Shortlist Size (Top K)", min_value=1, max_value=30, value=10)

        st.markdown('<div class="ws-sidebar-section">Scouting Preferences</div>', unsafe_allow_html=True)

        compatible_styles = [
            key for key, val in styles_dict.items() if val.get("position_group") == position_group
        ]
        style_choice = st.selectbox(
            "Playing Style",
            options=["None"] + compatible_styles,
            format_func=format_playing_style,
        )
        preferred_style = None if style_choice == "None" else style_choice

        preferred_attributes = st.multiselect(
            "Priority Attributes",
            options=attributes_list,
            format_func=format_attribute,
            placeholder="Select attributes to boost",
        )
        foot_choice = st.selectbox("Preferred Foot", options=["Any", "Right", "Left", "Both"])
        preferred_foot = None if foot_choice == "Any" else foot_choice

    # --- EXECUTE DETERMINISTIC ENGINE ---
    if name_query:
        norm_q = normalize_name(name_query)
        request = ScoutingRequest(
            hard_constraints=HardConstraints(min_minutes=0),
            soft_preferences=SoftPreferences(
                preferred_attributes=preferred_attributes,
                preferred_playing_style=preferred_style,
                preferred_foot=preferred_foot,
            ),
            season=settings.default_season,
            top_k=5000,
        )
        all_ranked, diag = service.search_players(request)
        ranked = [r for r in all_ranked if norm_q in normalize_name(r.player.full_name)][:top_k]
        for idx, item in enumerate(ranked, start=1):
            item.rank = idx
    else:
        request = ScoutingRequest(
            hard_constraints=HardConstraints(
                position_group=position_group,
                detailed_position=detailed_position,
                min_age=age_min,
                max_age=age_max,
                max_transfer_budget_eur=max_budget_eur,
                min_minutes=int(min_minutes),
                leagues=selected_leagues,
                include_missing_market_value=include_missing_mv,
                contract_expires_before_year=contract_before_year,
            ),
            soft_preferences=SoftPreferences(
                preferred_attributes=preferred_attributes,
                preferred_playing_style=preferred_style,
                preferred_foot=preferred_foot,
            ),
            season=settings.default_season,
            top_k=top_k,
        )
        ranked, diag = service.search_players(request)

# --- SUMMARY METRICS ---
avg_score = round(sum(r.compatibility_score for r in ranked) / len(ranked), 1) if ranked else 0.0
m1, m2, m3, m4 = st.columns(4)
m1.metric("Database Pool", f"{diag.total_candidates:,}")
m2.metric("Eligible Candidates", f"{diag.eligible_count:,}")
m3.metric("Displayed Shortlist", len(ranked))
m4.metric("Shortlist Avg. Score", f"{avg_score:.1f}" if ranked else "N/A")

st.markdown("<div style='height:0.65rem;'></div>", unsafe_allow_html=True)

if not ranked:
    st.info("No players match all active constraints. Adjust filters in the sidebar to broaden the cohort.")
    if diag.dropped_by_constraint:
        st.markdown('<div class="ws-section-title">Exclusion Diagnostics</div>', unsafe_allow_html=True)
        diag_df = pd.DataFrame(
            [
                {"Constraint": format_constraint(k), "Players Excluded": v}
                for k, v in sorted(diag.dropped_by_constraint.items(), key=lambda kv: kv[1], reverse=True)
            ]
        )
        st.dataframe(diag_df, width="stretch", hide_index=True)
    st.stop()

# --- MASTER TABLE ---
st.markdown(
    '<div class="ws-section-title">Ranked Shortlist — Select a row to inspect player profile</div>',
    unsafe_allow_html=True,
)

table_rows = [
    {
        "Rank": r.rank,
        "Player": r.player.full_name,
        "Age": r.player.age,
        "Club": r.player.current_club or "N/A",
        "League": r.player.league or "N/A",
        "Role": r.player.detailed_position or r.player.primary_position,
        "Foot": r.player.preferred_foot or "N/A",
        "Value": format_market_value(r.player.market_value_eur),
        "Contract": r.player.contract_expires[:4] if r.player.contract_expires else "N/A",
        "Min": r.metrics.minutes_played,
        "Score": r.compatibility_score,
    }
    for r in ranked
]

selection = st.dataframe(
    pd.DataFrame(table_rows),
    width="stretch",
    hide_index=True,
    on_select="rerun",
    selection_mode="single-row",
    column_config={
        "Rank": st.column_config.NumberColumn(width="small"),
        "Age": st.column_config.NumberColumn(width="small"),
        "Min": st.column_config.NumberColumn("Minutes", format="%d"),
        "Score": st.column_config.ProgressColumn(
            "Match Score",
            min_value=0.0,
            max_value=100.0,
            format="%.1f",
        ),
    },
)

selected_rows = selection.selection.rows if selection and selection.selection else []
selected_idx = selected_rows[0] if selected_rows and selected_rows[0] < len(ranked) else 0

render_value_for_money_map(ranked, score_label="Match Score", expanded=False, chart_key="ps_vfm_chart")

st.markdown("<div style='height:0.85rem;'></div>", unsafe_allow_html=True)
prof_head_l, prof_head_r = st.columns([3.0, 1.0])
with prof_head_l:
    st.markdown('<div class="ws-section-title">Player Profile & Score Transparency</div>', unsafe_allow_html=True)
with prof_head_r:
    if st.button("Refresh Live Market Value", width="stretch", key=f"ps_refresh_mv_{ranked[selected_idx].player.player_id}"):
        tm_provider = TransfermarktAPIProvider()
        pid = ranked[selected_idx].player.player_id
        with st.spinner("Fetching live Transfermarkt value..."):
            with SessionLocal() as tm_session:
                refreshed = tm_provider.refresh_players(tm_session, [pid])
        new_mv = refreshed.get(pid)
        if new_mv is not None:
            st.success(f"Updated market value: {format_market_value(new_mv)}")
            st.rerun()
        else:
            st.warning("Unable to refresh live value from Transfermarkt API.")

_render_player_detail(ranked[selected_idx])

# Quick "Add to Shortlist" action
with SessionLocal() as sl_session:
    existing_shortlists = list_shortlists(sl_session)
if existing_shortlists:
    st.markdown("<div style='height:0.35rem;'></div>", unsafe_allow_html=True)
    sl_c1, sl_c2, sl_c3 = st.columns([1.4, 1.8, 0.9])
    with sl_c1:
        target_sl_id = st.selectbox(
            "Add to Shortlist",
            options=[s.shortlist_id for s in existing_shortlists],
            format_func=lambda sid: next(s.name for s in existing_shortlists if s.shortlist_id == sid),
            label_visibility="collapsed",
            key="ps_sl_select",
        )
    with sl_c2:
        ps_note = st.text_input(
            "Note",
            placeholder="Optional scout note for shortlist...",
            label_visibility="collapsed",
            key="ps_sl_note",
        )
    with sl_c3:
        if st.button("Save to Shortlist", width="stretch", key="ps_sl_btn"):
            with SessionLocal() as sl_session:
                add_player_to_shortlist(
                    sl_session,
                    shortlist_id=target_sl_id,
                    player_id=ranked[selected_idx].player.player_id,
                    notes=ps_note,
                )
            st.success(f"Added {ranked[selected_idx].player.full_name} to shortlist.")
