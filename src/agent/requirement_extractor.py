from __future__ import annotations

from typing import Literal

import yaml
from pydantic import BaseModel, Field

from configs.settings import settings
from src.agent.llm_client import LLMClientProtocol
from src.processing.cleaner import POSITION_MAP
from src.schemas.scouting_request import (
    HardConstraints,
    PositionGroup,
    ScoutingRequest,
    SoftPreferences,
)


class _ExtractedHardConstraints(BaseModel):
    position_group: PositionGroup | None = None
    detailed_position: str | None = None
    min_age: int | None = None
    max_age: int | None = None
    max_transfer_budget_eur: int | None = None
    min_minutes: int = 450
    leagues: list[str] = Field(default_factory=list)
    nationalities: list[str] = Field(default_factory=list)
    include_missing_market_value: bool = False
    contract_expires_before_year: int | None = None


class _ExtractedSoftPreferences(BaseModel):
    """Gemini-compatible schema without free-form dict fields (no additionalProperties)."""

    preferred_attributes: list[str] = Field(default_factory=list)
    preferred_playing_style: str | None = None
    preferred_foot: Literal["Left", "Right", "Both"] | None = None


class _ExtractedScoutingRequest(BaseModel):
    hard_constraints: _ExtractedHardConstraints = Field(default_factory=_ExtractedHardConstraints)
    soft_preferences: _ExtractedSoftPreferences = Field(default_factory=_ExtractedSoftPreferences)
    season: str = settings.default_season
    top_k: int = 10
    similar_to_player_name: str | None = None
    missing_mandatory_fields: list[str] = Field(default_factory=list)

    def to_scouting_request(self, raw_query: str) -> ScoutingRequest:
        min_age = self.hard_constraints.min_age
        max_age = self.hard_constraints.max_age
        if min_age is not None and max_age is not None and min_age > max_age:
            min_age, max_age = max_age, min_age

        return ScoutingRequest(
            hard_constraints=HardConstraints(
                position_group=self.hard_constraints.position_group,
                detailed_position=self.hard_constraints.detailed_position,
                min_age=min_age,
                max_age=max_age,
                max_transfer_budget_eur=self.hard_constraints.max_transfer_budget_eur,
                min_minutes=max(int(self.hard_constraints.min_minutes or 0), 0),
                leagues=self.hard_constraints.leagues,
                nationalities=self.hard_constraints.nationalities,
                include_missing_market_value=self.hard_constraints.include_missing_market_value,
                contract_expires_before_year=self.hard_constraints.contract_expires_before_year,
            ),
            soft_preferences=SoftPreferences(
                preferred_attributes=self.soft_preferences.preferred_attributes,
                preferred_playing_style=self.soft_preferences.preferred_playing_style,
                preferred_foot=self.soft_preferences.preferred_foot,
            ),
            season=self.season or settings.default_season,
            top_k=min(max(int(self.top_k or 10), 1), 50),
            similar_to_player_name=(
                self.similar_to_player_name.strip()
                if self.similar_to_player_name and self.similar_to_player_name.strip()
                else None
            ),
            raw_query=raw_query,
            missing_mandatory_fields=list(self.missing_mandatory_fields),
        )


class RequirementExtractor:
    """Translates natural-language scouting briefs into validated ScoutingRequest objects."""

    def __init__(self, llm_client: LLMClientProtocol) -> None:
        self.llm_client = llm_client
        with open(settings.configs_dir / "playing_styles.yaml", encoding="utf-8") as f:
            cfg = yaml.safe_load(f)
        self.valid_attributes = sorted(cfg.get("attribute_to_feature", {}).keys())
        self.valid_styles = sorted(cfg.get("playing_styles", {}).keys())

    def _build_system_instruction(self, available_filters: dict[str, list[str]] | None = None) -> str:
        leagues_str = ", ".join((available_filters or {}).get("leagues", [])) or "Premier League, Serie A, La Liga, Bundesliga, Ligue 1"
        roles_str = ", ".join((available_filters or {}).get("detailed_positions", [])) or "GK, CB, LB, RB, DM, CM, AM, LW, RW, CF, ST"
        styles_str = ", ".join(self.valid_styles)
        attrs_str = ", ".join(self.valid_attributes)

        return (
            "You are a football scouting requirement parser. Convert the user's scouting brief "
            "(which may be written in English, Italian, or another language) into the exact JSON schema.\n\n"
            "Strict extraction rules:\n"
            "1. Map position_group ONLY to: GK, DF, MF, FW. If the user specifies a role (e.g. 'left-back', 'striker', 'box-to-box midfielder', 'CM'), "
            "set BOTH position_group and detailed_position (using codes: " + roles_str + ").\n"
            "2. If the user asks for a replacement for or a player similar to a named player (e.g. 'replace Anguissa', 'simile a Zielinski'), "
            "set similar_to_player_name to that player's name (e.g. 'Anguissa', 'Zielinski').\n"
            "3. If NO position/role AND NO similar_to_player_name are mentioned anywhere in the conversation, leave them null "
            "and add 'position_group' to missing_mandatory_fields.\n"
            "4. Convert budget amounts into integer EUR (e.g. '€15M' or '15 milioni' -> 15000000). Leave null if not specified.\n"
            "5. Set min_age / max_age from phrases like 'under 23' (max_age=23) or '20 to 25' (min_age=20, max_age=25).\n"
            "6. Match leagues ONLY from available leagues when the user explicitly filters by league: " + leagues_str + ".\n"
            "7. Match preferred_playing_style ONLY from: " + styles_str + " (otherwise null).\n"
            "8. Match preferred_attributes ONLY from: " + attrs_str + ".\n"
            "9. Match preferred_foot ONLY to: Left, Right, Both (otherwise null).\n"
            "10. If the user mentions expiring contracts (e.g. 'in scadenza 2027'), set contract_expires_before_year.\n"
            f"11. Use season='{settings.default_season}' unless the user explicitly requests another season.\n"
            "12. Never invent constraints the user did not ask for."
        )

    def extract(
        self,
        user_query: str,
        conversation_history: list[dict[str, str]] | None = None,
        available_filters: dict[str, list[str]] | None = None,
    ) -> ScoutingRequest:
        history_lines: list[str] = []
        if conversation_history:
            for turn in conversation_history[-6:]:
                role = turn.get("role", "user").upper()
                content = turn.get("content", "").strip()
                if content:
                    history_lines.append(f"{role}: {content}")

        history_block = "\n".join(history_lines)
        prompt = (
            f"Conversation context:\n{history_block}\n\nLatest user request:\n{user_query}"
            if history_block
            else f"User scouting request:\n{user_query}"
        )

        extracted = self.llm_client.generate_structured(
            system_instruction=self._build_system_instruction(available_filters),
            prompt=prompt,
            response_schema=_ExtractedScoutingRequest,
            temperature=0.0,
        )

        if isinstance(extracted, ScoutingRequest):
            req = extracted
            req.raw_query = user_query
        else:
            req = extracted.to_scouting_request(raw_query=user_query)

        if not req.season:
            req.season = settings.default_season

        # Infer position_group from detailed_position if the LLM omitted it
        if req.hard_constraints.position_group is None and req.hard_constraints.detailed_position:
            code = req.hard_constraints.detailed_position.strip().upper()
            inferred = POSITION_MAP.get(code)
            if inferred in ("GK", "DF", "MF", "FW"):
                req.hard_constraints.position_group = inferred  # type: ignore[assignment]

        # Enforce mandatory field check deterministically
        has_role = (
            req.hard_constraints.position_group is not None
            or req.hard_constraints.detailed_position is not None
            or bool(req.similar_to_player_name)
        )
        if not has_role and "position_group" not in req.missing_mandatory_fields:
            req.missing_mandatory_fields.append("position_group")
        elif has_role and "position_group" in req.missing_mandatory_fields:
            req.missing_mandatory_fields = [
                f for f in req.missing_mandatory_fields if f != "position_group"
            ]

        # Filter out any unrecognized styles/attributes gracefully
        if req.soft_preferences.preferred_playing_style not in self.valid_styles:
            req.soft_preferences.preferred_playing_style = None
        req.soft_preferences.preferred_attributes = [
            a for a in req.soft_preferences.preferred_attributes if a in self.valid_attributes
        ]

        return req
