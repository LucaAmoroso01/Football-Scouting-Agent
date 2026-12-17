import html

import pandas as pd
import streamlit as st

from app.charts import render_value_for_money_map
from app.labels import (
    format_attribute,
    format_constraint,
    format_detailed_position,
    format_market_value,
    format_playing_style,
    format_position_group,
)
from configs.settings import settings
from src.agent.llm_client import GeminiClient
from src.agent.orchestrator import AgentResponse, ScoutingOrchestrator
from src.agent.tools import ScoutingTools
from src.data_access.db import SessionLocal
from src.data_access.repositories import save_scouting_report
from src.services.scouting_service import ScoutingService


def _render_extracted_summary(resp: AgentResponse) -> None:
    hc = resp.extracted_request.hard_constraints
    sp = resp.extracted_request.soft_preferences
    pills: list[str] = []

    if resp.target_player is not None:
        pills.append(
            f'<span class="ws-pill ws-pill-pos">Similar to: {html.escape(resp.target_player.full_name)}</span>'
        )
    elif hc.position_group:
        pills.append(f'<span class="ws-pill ws-pill-pos">{html.escape(format_position_group(hc.position_group))}</span>')
    if hc.detailed_position:
        pills.append(f'<span class="ws-pill">Role: {html.escape(format_detailed_position(hc.detailed_position))}</span>')
    if hc.min_age is not None or hc.max_age is not None:
        age_str = f"{hc.min_age or 16}–{hc.max_age or 40}"
        pills.append(f'<span class="ws-pill">Age: {age_str}</span>')
    if hc.max_transfer_budget_eur is not None:
        pills.append(f'<span class="ws-pill">Budget: ≤ {html.escape(format_market_value(hc.max_transfer_budget_eur))}</span>')
    if hc.min_minutes:
        pills.append(f'<span class="ws-pill">Min: ≥ {hc.min_minutes:,}</span>')
    if hc.leagues:
        pills.append(f'<span class="ws-pill">Leagues: {html.escape(", ".join(hc.leagues))}</span>')
    if hc.contract_expires_before_year is not None:
        pills.append(f'<span class="ws-pill">Contract ≤ {hc.contract_expires_before_year}</span>')
    if sp.preferred_playing_style:
        pills.append(f'<span class="ws-pill">Style: {html.escape(format_playing_style(sp.preferred_playing_style))}</span>')
    if sp.preferred_attributes:
        attrs = ", ".join(format_attribute(a) for a in sp.preferred_attributes)
        pills.append(f'<span class="ws-pill">Priority: {html.escape(attrs)}</span>')
    if sp.preferred_foot:
        pills.append(f'<span class="ws-pill">Foot: {html.escape(sp.preferred_foot)}</span>')

    if pills:
        st.markdown(f'<div class="ws-meta-pills" style="margin-bottom:0.75rem;">{"".join(pills)}</div>', unsafe_allow_html=True)


def _render_agent_artifacts(resp: AgentResponse, msg_idx: int = 0) -> None:
    _render_extracted_summary(resp)

    if resp.status == "no_results" and resp.diagnostics and resp.diagnostics.dropped_by_constraint:
        diag_df = pd.DataFrame(
            [
                {"Constraint": format_constraint(k), "Players Excluded": v}
                for k, v in sorted(resp.diagnostics.dropped_by_constraint.items(), key=lambda kv: kv[1], reverse=True)
            ]
        )
        st.dataframe(diag_df, width="stretch", hide_index=True)

    if resp.similar_players:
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
            for s in resp.similar_players
        ]
        st.dataframe(
            pd.DataFrame(sim_rows),
            width="stretch",
            hide_index=True,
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
        render_value_for_money_map(
            resp.similar_players,
            score_label="Similarity (%)",
            expanded=False,
            chart_key=f"asst_sim_vfm_{msg_idx}",
        )

    if resp.ranked_players:
        rows = [
            {
                "Rank": r.rank,
                "Player": r.player.full_name,
                "Age": r.player.age,
                "Club": r.player.current_club or "N/A",
                "League": r.player.league or "N/A",
                "Role": r.player.detailed_position or r.player.primary_position,
                "Foot": r.player.preferred_foot or "N/A",
                "Value": format_market_value(r.player.market_value_eur),
                "Minutes": r.metrics.minutes_played,
                "Score": r.compatibility_score,
            }
            for r in resp.ranked_players
        ]
        st.dataframe(
            pd.DataFrame(rows),
            width="stretch",
            hide_index=True,
            column_config={
                "Rank": st.column_config.NumberColumn(width="small"),
                "Age": st.column_config.NumberColumn(width="small"),
                "Minutes": st.column_config.NumberColumn(format="%d"),
                "Score": st.column_config.ProgressColumn(
                    "Match Score",
                    min_value=0.0,
                    max_value=100.0,
                    format="%.1f",
                ),
            },
        )
        render_value_for_money_map(
            resp.ranked_players,
            score_label="Match Score",
            expanded=False,
            chart_key=f"asst_rank_vfm_{msg_idx}",
        )

    if resp.provenance:
        prov_str = "  |  ".join(
            f"{p.source_name} ({p.last_updated_at.strftime('%Y-%m-%d')})" for p in resp.provenance
        )
        st.markdown(
            f'<div class="ws-provenance">DATA PROVENANCE: {html.escape(prov_str)}</div>',
            unsafe_allow_html=True,
        )

    if resp.status == "completed" and (resp.ranked_players or resp.similar_players):
        if st.button("Save as Scouting Report", key=f"save_asst_rep_{msg_idx}"):
            import json

            req_json = resp.extracted_request.model_dump_json()
            items_payload = (
                [r.model_dump(mode="json") for r in resp.ranked_players]
                if resp.ranked_players
                else [s.model_dump(mode="json") for s in resp.similar_players]
            )
            with SessionLocal() as session:
                saved = save_scouting_report(
                    session=session,
                    request_json=req_json,
                    ranked_players_json=json.dumps(items_payload),
                    report_markdown=resp.message_markdown,
                    model_used=resp.model_used or "gemini",
                )
            st.success(f"Saved as Report #{saved.report_id}. Open **Scouting Reports** to export as PDF or Markdown.")


# --- PAGE HEADER ---
st.markdown(
    f'<div class="ws-header">'
    f'  <div>'
    f'    <div class="ws-header-title">Scouting Assistant</div>'
    f'    <div class="ws-header-sub">Conversational brief parsing backed by the deterministic quantitative engine</div>'
    f'  </div>'
    f'  <div class="ws-season-tag">SEASON {html.escape(settings.default_season)}</div>'
    f'</div>',
    unsafe_allow_html=True,
)

# --- SESSION STATE ---
if "assistant_messages" not in st.session_state:
    st.session_state.assistant_messages = []
if "pending_prompt" not in st.session_state:
    st.session_state.pending_prompt = None

# --- SIDEBAR ---
with st.sidebar:
    st.markdown('<div class="ws-sidebar-section">Model Configuration</div>', unsafe_allow_html=True)

    env_key_present = bool(settings.gemini_api_key and settings.gemini_api_key != "your_gemini_api_key_here")
    if env_key_present:
        st.caption("Gemini API key loaded from .env")
        session_api_key = settings.gemini_api_key
    else:
        session_api_key = st.text_input(
            "Gemini API Key (session only)",
            type="password",
            placeholder="Paste GEMINI_API_KEY or configure .env",
            help="Stored only in the current Streamlit session. For persistent setup, copy .env.example to .env.",
        )

    model_options = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
    if settings.gemini_model and settings.gemini_model not in model_options and settings.gemini_model != "gemini-2.5-flash":
        model_options.insert(0, settings.gemini_model)
    default_idx = model_options.index(settings.gemini_model) if settings.gemini_model in model_options else 0

    selected_model = st.selectbox(
        "Gemini Model",
        options=model_options,
        index=default_idx,
    )

    if st.button("Clear Conversation", width="stretch"):
        st.session_state.assistant_messages = []
        st.rerun()

    st.markdown('<div class="ws-sidebar-section">Sample Briefs</div>', unsafe_allow_html=True)
    example_briefs = [
        "Find a U23 replacement for Anguissa under €15M",
        "Find a U23 central midfielder under €20M in Serie A or Ligue 1",
        "Left-footed center back under 25 with contract expiring by 2027",
    ]
    for brief in example_briefs:
        if st.button(brief, width="stretch"):
            st.session_state.pending_prompt = brief

if not session_api_key:
    st.info(
        "Configure `GEMINI_API_KEY` to enable the Scouting Assistant. "
        "Copy `.env.example` to `.env` and add your key from Google AI Studio, "
        "or enter a temporary session key in the sidebar. "
        "The deterministic **Player Search** view works without an API key."
    )

# --- RENDER CHAT HISTORY ---
for idx, msg in enumerate(st.session_state.assistant_messages):
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        if msg.get("response") is not None:
            _render_agent_artifacts(msg["response"], msg_idx=idx)

# --- HANDLE INPUT ---
user_input = st.chat_input("Describe the player profile you are scouting...")
if st.session_state.pending_prompt:
    user_input = st.session_state.pending_prompt
    st.session_state.pending_prompt = None

if user_input:
    st.session_state.assistant_messages.append({"role": "user", "content": user_input})
    with st.chat_message("user"):
        st.markdown(user_input)

    with st.chat_message("assistant"):
        if not session_api_key:
            err_msg = "Gemini API key is missing. Add it in `.env` or the sidebar to run a conversational search."
            st.warning(err_msg)
            st.session_state.assistant_messages.append({"role": "assistant", "content": err_msg})
        else:
            with st.spinner("Parsing brief and querying deterministic scouting engine..."):
                try:
                    history_for_llm = [
                        {"role": m["role"], "content": m["content"]}
                        for m in st.session_state.assistant_messages[:-1]
                    ]
                    client = GeminiClient(api_key=session_api_key, model_name=selected_model)
                    with SessionLocal() as session:
                        service = ScoutingService(session)
                        tools = ScoutingTools(service)
                        orchestrator = ScoutingOrchestrator(llm_client=client, tools=tools)
                        agent_resp = orchestrator.handle_query(
                            user_query=user_input,
                            conversation_history=history_for_llm,
                            season=settings.default_season,
                        )

                    st.markdown(agent_resp.message_markdown)
                    _render_agent_artifacts(agent_resp, msg_idx=len(st.session_state.assistant_messages))
                    st.session_state.assistant_messages.append(
                        {
                            "role": "assistant",
                            "content": agent_resp.message_markdown,
                            "response": agent_resp,
                        }
                    )
                except Exception as exc:
                    err_text = f"Unable to complete scouting request: {exc}"
                    st.error(err_text)
                    st.session_state.assistant_messages.append({"role": "assistant", "content": err_text})
