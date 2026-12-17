from datetime import datetime

from pydantic import BaseModel, Field


class DataProvenance(BaseModel):
    source_name: str
    source_type: str
    last_updated_at: datetime


class PlayerProfile(BaseModel):
    player_id: int
    full_name: str
    age: int | None = None
    nationality: str | None = None
    current_club: str | None = None
    league: str | None = None
    primary_position: str
    detailed_position: str | None = None
    preferred_foot: str | None = None
    market_value_eur: int | None = None
    contract_expires: str | None = None


class PlayerMetricsSnapshot(BaseModel):
    season: str
    minutes_played: int
    is_low_sample: bool = False
    goals_p90: float | None = None
    assists_p90: float | None = None
    xg_p90: float | None = None
    xag_p90: float | None = None
    prg_passes_p90: float | None = None
    prg_carries_p90: float | None = None
    key_passes_p90: float | None = None
    tackles_int_p90: float | None = None
    recoveries_p90: float | None = None
    percentiles: dict[str, float] = Field(default_factory=dict)


class RankedPlayer(BaseModel):
    rank: int
    player: PlayerProfile
    metrics: PlayerMetricsSnapshot
    compatibility_score: float = Field(..., ge=0.0, le=100.0)
    score_breakdown: dict[str, float] = Field(
        default_factory=dict,
        description="Contributo pesato di ciascuna dimensione al punteggio finale",
    )
    warnings: list[str] = Field(
        default_factory=list,
        description="Es. campione ridotto o campi statistici mancanti",
    )
    provenance: list[DataProvenance] = Field(default_factory=list)


class EligibilityDiagnostics(BaseModel):
    total_candidates: int
    eligible_count: int
    dropped_by_constraint: dict[str, int] = Field(default_factory=dict)


class SimilarPlayer(BaseModel):
    rank: int
    player: PlayerProfile
    metrics: PlayerMetricsSnapshot
    similarity_score: float = Field(..., ge=0.0, le=100.0)
    shared_features_count: int = Field(..., ge=0)
    percentile_deltas: dict[str, float] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    provenance: list[DataProvenance] = Field(default_factory=list)