import html

import pandas as pd
import streamlit as st

from app.labels import format_market_value
from configs.settings import settings
from src.data_access.api_provider import TransfermarktAPIProvider
from src.data_access.db import SessionLocal
from src.data_access.repositories import (
    add_player_to_shortlist,
    create_shortlist,
    delete_shortlist,
    get_shortlist_items,
    list_shortlists,
    remove_player_from_shortlist,
)
from src.services.scouting_service import ScoutingService

st.markdown(
    f'<div class="ws-header">'
    f'  <div>'
    f'    <div class="ws-header-title">Saved Shortlists</div>'
    f'    <div class="ws-header-sub">Organize target players, scouting notes, CSV export, and live market value refresh</div>'
    f'  </div>'
    f'  <div class="ws-season-tag">SEASON {html.escape(settings.default_season)}</div>'
    f'</div>',
    unsafe_allow_html=True,
)

with st.sidebar:
    st.markdown('<div class="ws-sidebar-section">New Shortlist</div>', unsafe_allow_html=True)
    with st.form("create_shortlist_form", clear_on_submit=True):
        sl_name = st.text_input("Shortlist Name", placeholder="e.g. Napoli CM Targets 2027")
        sl_desc = st.text_area("Description (optional)", height=70, placeholder="Box-to-box profiles under €15M")
        if st.form_submit_button("Create Shortlist", width="stretch"):
            if sl_name.strip():
                with SessionLocal() as session:
                    create_shortlist(session, name=sl_name, description=sl_desc)
                st.rerun()
            else:
                st.warning("Enter a shortlist name.")

with SessionLocal() as session:
    shortlists = list_shortlists(session)
    all_candidates = ScoutingService(session).list_candidates(season=settings.default_season)

if not shortlists:
    st.info("No shortlists created yet. Create your first shortlist using the form in the sidebar.")
    st.stop()

sl_map = {s.shortlist_id: s for s in shortlists}
c_pick, c_del = st.columns([3.2, 0.7])
with c_pick:
    active_sl_id = st.selectbox(
        "Active Shortlist",
        options=[s.shortlist_id for s in shortlists],
        format_func=lambda sid: f"{sl_map[sid].name}  (Created {sl_map[sid].created_at.strftime('%Y-%m-%d')})",
    )
active_sl = sl_map[active_sl_id]
with c_del:
    st.markdown("<div style='height:1.65rem;'></div>", unsafe_allow_html=True)
    if st.button("Delete Shortlist", width="stretch"):
        with SessionLocal() as session:
            delete_shortlist(session, active_sl_id)
        st.rerun()

if active_sl.description:
    st.caption(active_sl.description)

# Add player form
cand_map = {c.player.player_id: c for c in all_candidates}
with st.expander("Add Player to Shortlist", expanded=False):
    with st.form("add_player_to_sl_form", clear_on_submit=True):
        a1, a2 = st.columns([1.8, 1.8])
        with a1:
            add_pid = st.selectbox(
                "Player",
                options=[c.player.player_id for c in all_candidates],
                format_func=lambda pid: (
                    f"{cand_map[pid].player.full_name} "
                    f"({cand_map[pid].player.current_club or 'N/A'} · "
                    f"{cand_map[pid].player.detailed_position or cand_map[pid].player.primary_position})"
                ),
            )
        with a2:
            scout_note = st.text_input("Scout Notes", placeholder="Strong duel recovery, watch contract expiry")
        if st.form_submit_button("Add to Shortlist"):
            with SessionLocal() as session:
                add_player_to_shortlist(session, shortlist_id=active_sl_id, player_id=add_pid, notes=scout_note)
            st.rerun()

with SessionLocal() as session:
    items = get_shortlist_items(session, active_sl_id)

if not items:
    st.info("This shortlist is empty. Add players from **Player Search** or using the form above.")
    st.stop()

rows = [
    {
        "Player": p.full_name,
        "Age": p.age,
        "Club": p.current_club or "N/A",
        "League": p.league or "N/A",
        "Role": p.detailed_position or p.primary_position,
        "Foot": p.preferred_foot or "N/A",
        "Market Value": format_market_value(p.market_value_eur),
        "Contract": p.contract_expires or "N/A",
        "Notes": item.notes or "—",
        "Added": item.added_at.strftime("%Y-%m-%d"),
    }
    for item, p in items
]
sl_df = pd.DataFrame(rows)
st.dataframe(sl_df, width="stretch", hide_index=True)

# Actions bar: CSV export, Remove player, Live Transfermarkt API refresh
act1, act2, act3 = st.columns([1.1, 1.3, 1.4])
with act1:
    st.download_button(
        "Export Shortlist CSV",
        data=sl_df.to_csv(index=False).encode("utf-8"),
        file_name=f"shortlist_{active_sl_id}.csv",
        mime="text/csv",
        width="stretch",
    )

with act2:
    if st.button("Refresh Market Values (Transfermarkt API)", width="stretch"):
        tm_provider = TransfermarktAPIProvider()
        pids = [p.player_id for _, p in items]
        with st.spinner("Querying transfermarkt-api for live market values..."):
            with SessionLocal() as session:
                refreshed = tm_provider.refresh_players(session, pids)
        updated_cnt = sum(1 for v in refreshed.values() if v is not None)
        if updated_cnt > 0:
            st.success(f"Refreshed market values for {updated_cnt}/{len(pids)} players.")
            st.rerun()
        else:
            st.warning(
                f"No market values could be refreshed from {tm_provider.base_url}. "
                "Verify network access or configure TRANSFERMARKT_API_URL in .env."
            )

with act3:
    rm_pid = st.selectbox(
        "Remove player",
        options=[p.player_id for _, p in items],
        format_func=lambda pid: next(p.full_name for _, p in items if p.player_id == pid),
        label_visibility="collapsed",
    )
    if st.button("Remove Selected Player", width="stretch"):
        with SessionLocal() as session:
            remove_player_from_shortlist(session, active_sl_id, rm_pid)
        st.rerun()
