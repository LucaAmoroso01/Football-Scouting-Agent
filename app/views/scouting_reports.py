import html

import pandas as pd
import streamlit as st

from app.labels import format_position_group
from configs.settings import settings
from src.agent.llm_client import GeminiClient
from src.agent.report_generator import ScoutingReportGenerator, export_report_pdf_bytes
from src.data_access.db import SessionLocal
from src.data_access.repositories import (
    delete_scouting_report,
    list_scouting_reports,
    list_user_feedback,
    save_scouting_report,
    save_user_feedback,
)
from src.schemas.scouting_request import HardConstraints, ScoutingRequest
from src.services.scouting_service import ScoutingService

st.markdown(
    f'<div class="ws-header">'
    f'  <div>'
    f'    <div class="ws-header-title">Scouting Reports</div>'
    f'    <div class="ws-header-sub">Grounded report generation, archival, Markdown export, and scout feedback loop</div>'
    f'  </div>'
    f'  <div class="ws-season-tag">SEASON {html.escape(settings.default_season)}</div>'
    f'</div>',
    unsafe_allow_html=True,
)

tab_archive, tab_new = st.tabs(["Saved Reports", "Generate Report"])

# =====================================================================
# TAB 1: SAVED REPORTS & FEEDBACK
# =====================================================================
with tab_archive:
    with SessionLocal() as session:
        reports = list_scouting_reports(session)

    if not reports:
        st.info("No scouting reports saved yet. Use the **Generate Report** tab to create one.")
    else:
        report_map = {r.report_id: r for r in reports}

        def _report_label(rid: int) -> str:
            rec = report_map[rid]
            ts = rec.created_at.strftime("%Y-%m-%d %H:%M")
            model = rec.model_used or "deterministic"
            return f"Report #{rid}  —  {ts} UTC  ({model})"

        c_sel, c_md, c_pdf, c_del = st.columns([2.1, 0.75, 0.75, 0.55])
        with c_sel:
            selected_rid = st.selectbox(
                "Select Report",
                options=[r.report_id for r in reports],
                format_func=_report_label,
            )
        selected_rec = report_map[selected_rid]

        with c_md:
            st.markdown("<div style='height:1.65rem;'></div>", unsafe_allow_html=True)
            st.download_button(
                "Export MD",
                data=selected_rec.report_markdown,
                file_name=f"scouting_report_{selected_rid}.md",
                mime="text/markdown",
                width="stretch",
            )
        with c_pdf:
            st.markdown("<div style='height:1.65rem;'></div>", unsafe_allow_html=True)
            pdf_bytes = export_report_pdf_bytes(
                markdown_text=selected_rec.report_markdown,
                title=f"ScoutIQ — Scouting Report #{selected_rid}",
                subtitle=f"Generated {selected_rec.created_at.strftime('%Y-%m-%d %H:%M')} UTC  |  Engine: {selected_rec.model_used or 'deterministic'}",
            )
            st.download_button(
                "Export PDF",
                data=pdf_bytes,
                file_name=f"scouting_report_{selected_rid}.pdf",
                mime="application/pdf",
                width="stretch",
            )
        with c_del:
            st.markdown("<div style='height:1.65rem;'></div>", unsafe_allow_html=True)
            if st.button("Delete", width="stretch", key=f"del_rep_{selected_rid}"):
                with SessionLocal() as session:
                    delete_scouting_report(session, selected_rid)
                st.rerun()

        st.markdown('<div class="ws-profile-card">', unsafe_allow_html=True)
        st.markdown(selected_rec.report_markdown)
        st.markdown("</div>", unsafe_allow_html=True)

        # Scout feedback loop
        st.markdown('<div class="ws-section-title">Scout Feedback</div>', unsafe_allow_html=True)
        with st.form(f"feedback_form_{selected_rid}", clear_on_submit=True):
            fc1, fc2 = st.columns([1.0, 2.5])
            with fc1:
                rating = st.slider("Report Usefulness (1–5)", min_value=1, max_value=5, value=4)
            with fc2:
                comment = st.text_input("Notes / Evaluation", placeholder="e.g. Accurate shortlist, budget constraints respected")
            submitted = st.form_submit_button("Submit Feedback")
            if submitted:
                with SessionLocal() as session:
                    save_user_feedback(
                        session=session,
                        rating=rating,
                        comment=comment,
                        report_id=selected_rid,
                    )
                st.success("Feedback recorded.")

        with SessionLocal() as session:
            fb_list = list_user_feedback(session, report_id=selected_rid)
        if fb_list:
            fb_rows = [
                {
                    "Date (UTC)": fb.created_at.strftime("%Y-%m-%d %H:%M"),
                    "Rating": f"{fb.rating}/5",
                    "Comment": fb.comment or "—",
                }
                for fb in fb_list
            ]
            st.dataframe(pd.DataFrame(fb_rows), width="stretch", hide_index=True)

# =====================================================================
# TAB 2: GENERATE NEW GROUNDED REPORT
# =====================================================================
with tab_new:
    with SessionLocal() as session:
        avail = ScoutingService(session).get_available_filters(season=settings.default_season)

    with st.form("generate_report_form"):
        c1, c2, c3 = st.columns(3)
        with c1:
            pos_group = st.selectbox(
                "Position Group",
                options=["MF", "DF", "FW", "GK"],
                format_func=format_position_group,
            )
            age_min, age_max = st.slider("Age Range", 16, 40, (18, 26))
        with c2:
            use_budget = st.checkbox("Apply Transfer Budget Cap", value=True)
            budget_m = st.slider("Max Budget (€M)", 1, 100, 20)
            include_mv = st.checkbox("Include unknown market value", value=False)
        with c3:
            min_mins = st.number_input("Minimum Minutes", 0, 3500, settings.min_minutes_threshold, step=90)
            leagues = st.multiselect("Leagues", options=avail["leagues"], placeholder="All leagues")
            top_k = st.slider("Shortlist Size", 3, 20, 8)

        env_key_ok = bool(settings.gemini_api_key and settings.gemini_api_key != "your_gemini_api_key_here")
        mode_options = ["Deterministic Template (Offline)"]
        if env_key_ok:
            mode_options.insert(0, "Gemini Grounded Narrative (AI)")
        gen_mode = st.radio("Report Engine", options=mode_options, horizontal=True)

        create_btn = st.form_submit_button("Generate & Save Report", type="primary")

    if create_btn:
        req = ScoutingRequest(
            hard_constraints=HardConstraints(
                position_group=pos_group,
                min_age=age_min,
                max_age=age_max,
                max_transfer_budget_eur=(budget_m * 1_000_000) if use_budget else None,
                min_minutes=int(min_mins),
                leagues=leagues,
                include_missing_market_value=include_mv,
            ),
            season=settings.default_season,
            top_k=top_k,
        )

        with SessionLocal() as session:
            ranked, diag = ScoutingService(session).search_players(req)

        if not ranked:
            st.warning("No eligible players found for these constraints. Broaden filters to generate a report.")
        else:
            llm_client = None
            if gen_mode.startswith("Gemini"):
                llm_client = GeminiClient()

            with st.spinner("Generating grounded scouting report..."):
                try:
                    generator = ScoutingReportGenerator(llm_client=llm_client)
                    report = generator.generate(request=req, shortlist=ranked, diagnostics=diag)
                    req_json, shortlist_json = generator.serialize_for_db(report)
                    with SessionLocal() as session:
                        saved = save_scouting_report(
                            session=session,
                            request_json=req_json,
                            ranked_players_json=shortlist_json,
                            report_markdown=report.summary_markdown,
                            model_used=report.model_used,
                        )
                    st.success(f"Report #{saved.report_id} generated and saved (model: {report.model_used}).")
                    st.markdown(report.summary_markdown)
                except Exception as exc:
                    st.error(f"Unable to generate report: {exc}")
