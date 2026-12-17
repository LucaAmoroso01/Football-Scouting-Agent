from typing import Literal

from pydantic import BaseModel, Field, model_validator

PositionGroup = Literal["GK", "DF", "MF", "FW"]


class HardConstraints(BaseModel):
    position_group: PositionGroup | None = Field(
        default=None, description="Ruolo standardizzato: GK, DF, MF, FW"
    )
    detailed_position: str | None = Field(
        default=None, description="Sottoruolo specifico, es. CM, DM, CB, LW, ST"
    )
    min_age: int | None = Field(default=None, ge=15, le=45)
    max_age: int | None = Field(default=None, ge=15, le=45)
    max_transfer_budget_eur: int | None = Field(
        default=None, ge=0, description="Budget massimo in Euro"
    )
    min_minutes: int = Field(
        default=450, ge=0, description="Minuti minimi giocati nella stagione"
    )
    leagues: list[str] = Field(default_factory=list)
    nationalities: list[str] = Field(default_factory=list)
    include_missing_market_value: bool = Field(
        default=False,
        description="Se True, include giocatori senza valore di mercato noto anche con budget attivo",
    )
    contract_expires_before_year: int | None = Field(
        default=None,
        ge=2025,
        le=2035,
        description="Include only players whose contract expires in or before this year (e.g. 2027).",
    )

    @model_validator(mode="after")
    def validate_age_range(self) -> "HardConstraints":
        if self.min_age is not None and self.max_age is not None:
            if self.min_age > self.max_age:
                raise ValueError("min_age non può essere maggiore di max_age")
        return self


class SoftPreferences(BaseModel):
    preferred_attributes: list[str] = Field(
        default_factory=list,
        description="Attributi desiderati mappati in playing_styles.yaml",
    )
    preferred_playing_style: str | None = Field(
        default=None, description="Stile di gioco target, es. technical_box_to_box"
    )
    preferred_foot: Literal["Left", "Right", "Both"] | None = None
    custom_weights: dict[str, float] | None = Field(
        default=None,
        description="Override opzionale dei pesi (es. {'pct_passing': 0.5, 'pct_defensive': 0.5})",
    )


class ScoutingRequest(BaseModel):
    hard_constraints: HardConstraints = Field(default_factory=HardConstraints)
    soft_preferences: SoftPreferences = Field(default_factory=SoftPreferences)
    season: str = "2026-2027"
    top_k: int = Field(default=10, ge=1, le=50)
    similar_to_player_name: str | None = Field(
        default=None,
        description="Optional target player name to find statistical replacements for (e.g. 'Frank Anguissa').",
    )
    raw_query: str | None = None
    missing_mandatory_fields: list[str] = Field(default_factory=list)

    def is_complete(self) -> bool:
        """A minimal valid request requires either a role/position OR a target player to match."""
        has_role = (
            self.hard_constraints.position_group is not None
            or self.hard_constraints.detailed_position is not None
            or bool(self.similar_to_player_name and self.similar_to_player_name.strip())
        )
        return has_role and len(self.missing_mandatory_fields) == 0