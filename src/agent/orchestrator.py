from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from src.agent.llm_client import LLMClientProtocol
from src.agent.requirement_extractor import RequirementExtractor
from src.agent.tools import ScoutingTools
from src.schemas.player import (
    DataProvenance,
    EligibilityDiagnostics,
    PlayerProfile,
    RankedPlayer,
    SimilarPlayer,
)
from src.schemas.scouting_request import ScoutingRequest


class AgentResponse(BaseModel):
    status: Literal["needs_clarification", "no_results", "completed"]
    message_markdown: str
    extracted_request: ScoutingRequest
    ranked_players: list[RankedPlayer] = Field(default_factory=list)
    target_player: PlayerProfile | None = None
    similar_players: list[SimilarPlayer] = Field(default_factory=list)
    diagnostics: EligibilityDiagnostics | None = None
    relaxation_suggestions: list[str] = Field(default_factory=list)
    provenance: list[DataProvenance] = Field(default_factory=list)
    model_used: str = ""


SYNTHESIS_SYSTEM_INSTRUCTION = (
    "You are a professional football scouting analyst. You write concise, executive scouting summaries "
    "strictly grounded in the deterministic JSON output provided by the quantitative scouting engine.\n\n"
    "MANDATORY GROUNDING RULES:\n"
    "1. Use ONLY players, numbers, percentiles, market values, and warnings present in the JSON payload.\n"
    "2. NEVER invent statistics, transfer fees, tactical traits, or match events not supported by the JSON.\n"
    "3. If a metric or market_value_eur is null, explicitly state it is unavailable — NEVER treat null as 0.\n"
    "4. Highlight the top 3–5 candidates, explain why they rank well based on their score_breakdown and percentiles, "
    "and mention any relevant warnings (e.g. low sample size, excluded missing dimensions, preferred foot mismatch).\n"
    "5. End with a short 'Data Sources' line citing every source_name and last_updated_at from the JSON.\n"
    "6. Write in clear, professional English with no emojis."
)


class ScoutingOrchestrator:
    """Single Orchestrator Agent coordinating structured extraction, deterministic tools, and grounded synthesis."""

    def __init__(
        self,
        llm_client: LLMClientProtocol,
        tools: ScoutingTools,
        extractor: RequirementExtractor | None = None,
    ) -> None:
        self.llm_client = llm_client
        self.tools = tools
        self.extractor = extractor or RequirementExtractor(llm_client)

    def handle_query(
        self,
        user_query: str,
        conversation_history: list[dict[str, str]] | None = None,
        season: str | None = None,
    ) -> AgentResponse:
        available_filters = self.tools.get_available_filters(season=season) if season else None
        request = self.extractor.extract(
            user_query=user_query,
            conversation_history=conversation_history,
            available_filters=available_filters,
        )
        if season:
            request.season = season

        # 1. Incomplete request -> ask targeted clarifying question without running a blind search
        if not request.is_complete():
            clarification_msg = (
                "To run a targeted scouting search, please specify the **target position or role** "
                "(e.g., Central Midfielder, Center Back, Left Winger, or Goalkeeper).\n\n"
                "You can also optionally include an **age range**, **transfer budget cap**, "
                "**preferred foot**, **league**, or **playing style**."
            )
            return AgentResponse(
                status="needs_clarification",
                message_markdown=clarification_msg,
                extracted_request=request,
                model_used=self.llm_client.model_name,
            )

        # 1b. Statistical replacement / similar-player flow when a target player is named
        if request.similar_to_player_name:
            target_cand = self.tools.resolve_player_by_name(
                request.similar_to_player_name, season=request.season
            )
            if target_cand is None:
                return AgentResponse(
                    status="no_results",
                    message_markdown=(
                        f"Could not find a player matching **{request.similar_to_player_name}** "
                        f"in the **{request.season}** database. Check the spelling or provide a "
                        "position and scouting constraints instead."
                    ),
                    extracted_request=request,
                    model_used=self.llm_client.model_name,
                )

            target_cand, similar, diagnostics = self.tools.find_similar_players(
                target_player_id=target_cand.player.player_id,
                season=request.season,
                top_k=request.top_k,
                constraints=request.hard_constraints,
            )

            if diagnostics.eligible_count == 0 or not similar:
                suggestions = self.tools.suggest_relaxations(diagnostics)
                bullets = "\n".join(f"- {s}" for s in suggestions)
                return AgentResponse(
                    status="no_results",
                    message_markdown=(
                        f"Found target **{target_cand.player.full_name}** ({target_cand.player.current_club or 'N/A'}), "
                        f"but no replacement candidates satisfied all active constraints.\n\n"
                        f"**Recommended constraint adjustments:**\n{bullets}"
                    ),
                    extracted_request=request,
                    target_player=target_cand.player,
                    diagnostics=diagnostics,
                    relaxation_suggestions=suggestions,
                    model_used=self.llm_client.model_name,
                )

            seen_sources: set[str] = set()
            provenance_list: list[DataProvenance] = []
            for item in similar:
                for prov in item.provenance:
                    if prov.source_name not in seen_sources:
                        seen_sources.add(prov.source_name)
                        provenance_list.append(prov)

            serialized = self.tools.serialize_similar_for_llm(
                target_cand, similar, diagnostics, request
            )
            synthesis_prompt = (
                f"Original scouting brief: {user_query}\n\n"
                f"Deterministic player-similarity engine output (JSON):\n{serialized}\n\n"
                "Write a concise, grounded replacement analysis comparing the top 3–5 similar candidates "
                "against the target player strictly using the numbers and data sources in this JSON."
            )
            summary_md = self.llm_client.generate_text(
                system_instruction=SYNTHESIS_SYSTEM_INSTRUCTION,
                prompt=synthesis_prompt,
                temperature=0.2,
            )
            return AgentResponse(
                status="completed",
                message_markdown=summary_md,
                extracted_request=request,
                target_player=target_cand.player,
                similar_players=similar,
                diagnostics=diagnostics,
                provenance=provenance_list,
                model_used=self.llm_client.model_name,
            )

        # 2. Run deterministic weighted search engine
        ranked, diagnostics = self.tools.search_players(request)

        # 3. Zero eligible candidates -> deterministic relaxation suggestions
        if diagnostics.eligible_count == 0 or not ranked:
            suggestions = self.tools.suggest_relaxations(diagnostics)
            bullets = "\n".join(f"- {s}" for s in suggestions)
            no_results_msg = (
                f"No players in the **{request.season}** database satisfied all hard constraints "
                f"(evaluated **{diagnostics.total_candidates:,}** candidates).\n\n"
                f"**Recommended constraint adjustments:**\n{bullets}"
            )
            return AgentResponse(
                status="no_results",
                message_markdown=no_results_msg,
                extracted_request=request,
                diagnostics=diagnostics,
                relaxation_suggestions=suggestions,
                model_used=self.llm_client.model_name,
            )

        # 4. Collect deduplicated provenance from deterministic results
        seen_sources: set[str] = set()
        provenance_list: list[DataProvenance] = []
        for item in ranked:
            for prov in item.provenance:
                if prov.source_name not in seen_sources:
                    seen_sources.add(prov.source_name)
                    provenance_list.append(prov)

        # 5. Grounded natural-language synthesis via LLM
        serialized = self.tools.serialize_shortlist_for_llm(ranked, diagnostics, request)
        synthesis_prompt = (
            f"Original scouting brief: {user_query}\n\n"
            f"Deterministic scouting engine output (JSON):\n{serialized}\n\n"
            "Write a concise, grounded scouting summary based strictly on this JSON."
        )
        summary_md = self.llm_client.generate_text(
            system_instruction=SYNTHESIS_SYSTEM_INSTRUCTION,
            prompt=synthesis_prompt,
            temperature=0.2,
        )

        return AgentResponse(
            status="completed",
            message_markdown=summary_md,
            extracted_request=request,
            ranked_players=ranked,
            diagnostics=diagnostics,
            provenance=provenance_list,
            model_used=self.llm_client.model_name,
        )
