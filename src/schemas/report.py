from datetime import UTC, datetime

from pydantic import BaseModel, Field

from src.schemas.player import DataProvenance, RankedPlayer
from src.schemas.scouting_request import ScoutingRequest


class ScoutingReport(BaseModel):
    report_id: int | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    request: ScoutingRequest
    shortlist: list[RankedPlayer]
    summary_markdown: str = ""
    model_used: str | None = None
    data_sources: list[DataProvenance] = Field(default_factory=list)