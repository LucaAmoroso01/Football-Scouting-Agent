import streamlit as st
from sqlalchemy import func, select

from app.styles import apply_custom_css
from configs.settings import settings
from src.data_access.db import SessionLocal, init_db
from src.data_access.models import DataSource, Player

st.set_page_config(
    page_title="ScoutIQ — Football Scouting",
    layout="wide",
    initial_sidebar_state="expanded",
)

apply_custom_css()
init_db()

pages = [
    st.Page("views/player_search.py", title="Player Search", default=True),
    st.Page("views/scouting_assistant.py", title="Scouting Assistant"),
    st.Page("views/player_comparison.py", title="Player Comparison"),
    st.Page("views/scouting_reports.py", title="Scouting Reports"),
    st.Page("views/saved_shortlists.py", title="Saved Shortlists"),
]

nav = st.navigation(pages)
nav.run()

# Discreet data provenance popover at the bottom of the sidebar
with st.sidebar:
    st.markdown("<div style='height:0.65rem;'></div>", unsafe_allow_html=True)
    with st.popover("Data Sources & Coverage", width="stretch"):
        with SessionLocal() as session:
            total_players = session.scalar(select(func.count(Player.player_id))) or 0
            mv_count = session.scalar(
                select(func.count(Player.player_id)).where(Player.market_value_eur.is_not(None))
            ) or 0
            sources = session.scalars(
                select(DataSource).order_by(DataSource.last_updated_at.desc())
            ).all()

        st.markdown(f"**Season:** `{settings.default_season}`")
        st.caption(f"{total_players:,} players indexed · {mv_count:,} with market value")
        if sources:
            for src in sources:
                st.markdown(
                    f"- **{src.name}** (`{src.source_type.upper()}`)  \n"
                    f"  Updated: `{src.last_updated_at.strftime('%Y-%m-%d %H:%M')} UTC`"
                )
        else:
            st.caption("No data sources registered yet.")
