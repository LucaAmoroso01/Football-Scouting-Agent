from datetime import UTC, datetime

import pandas as pd
import pytest
from sqlalchemy.orm import sessionmaker

from src.agent.llm_client import GeminiClient
from src.agent.orchestrator import ScoutingOrchestrator
from src.agent.tools import ScoutingTools
from src.data_access.db import create_db_engine, init_db
from src.data_access.repositories import save_engineered_dataset
from src.processing.cleaner import clean_and_validate
from src.processing.feature_engineering import compute_features
from src.schemas.scouting_request import (
    HardConstraints,
    ScoutingRequest,
    SoftPreferences,
)
from src.services.scouting_service import ScoutingService


class MockLLMClient:
    """Deterministic test double implementing LLMClientProtocol."""

    def __init__(self, structured_response: ScoutingRequest, text_response: str = "Grounded summary.") -> None:
        self.model_name = "mock-gemini-2.5-flash"
        self.structured_response = structured_response
        self.text_response = text_response
        self.last_text_prompt: str | None = None
        self.text_calls: int = 0

    def generate_structured(self, system_instruction, prompt, response_schema, temperature=0.0):
        return self.structured_response.model_copy(deep=True)

    def generate_text(self, system_instruction, prompt, temperature=0.2) -> str:
        self.text_calls += 1
        self.last_text_prompt = prompt
        return self.text_response


def _build_service() -> ScoutingService:
    engine = create_db_engine("sqlite:///:memory:")
    init_db(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    raw = pd.DataFrame([
        {
            "full_name": "Marco Valenti", "age": 21, "nationality": "Italy", "current_club": "Bologna",
            "league": "Serie A", "position": "CM", "preferred_foot": "Right", "market_value_eur": 12_000_000,
            "minutes_played": 2160, "goals": 4, "assists": 7, "xg": 3.5, "xag": 6.1,
            "pass_completion_pct": 90.0, "progressive_passes": 150, "progressive_carries": 72,
            "key_passes": 48, "tackles": 38, "interceptions": 24, "recoveries": 130,
        },
        {
            "full_name": "Lucas Moreau", "age": 22, "nationality": "France", "current_club": "Lille",
            "league": "Ligue 1", "position": "CM", "preferred_foot": "Left", "market_value_eur": 14_500_000,
            "minutes_played": 1980, "goals": 2, "assists": 3, "xg": 2.0, "xag": 3.1,
            "pass_completion_pct": 84.0, "progressive_passes": 95, "progressive_carries": 85,
            "key_passes": 25, "tackles": 78, "interceptions": 54, "recoveries": 195,
        },
        {
            "full_name": "Tomás Silva", "age": 19, "nationality": "Portugal", "current_club": "Braga",
            "league": "Primeira Liga", "position": "CM", "preferred_foot": "Right", "market_value_eur": None,
            "minutes_played": 600, "goals": 2, "assists": 1, "xg": 1.5, "xag": 1.0,
            "pass_completion_pct": 82.0, "progressive_passes": 30, "progressive_carries": 20,
            "key_passes": 10, "tackles": 15, "interceptions": 10, "recoveries": 40,
        },
    ])
    cleaned = clean_and_validate(raw)
    featured = compute_features(cleaned)
    provenance = {
        "name": "test_agent_dataset",
        "source_type": "csv",
        "source_url": "memory",
        "last_updated_at": datetime(2026, 12, 1, 12, 0, tzinfo=UTC).replace(tzinfo=None),
        "notes": "agent integration test",
    }
    save_engineered_dataset(session, featured, provenance, season="2026-2027")
    return ScoutingService(session=session)


def test_orchestrator_requests_clarification_when_position_missing():
    service = _build_service()
    mock_llm = MockLLMClient(
        structured_response=ScoutingRequest(
            hard_constraints=HardConstraints(max_age=23, max_transfer_budget_eur=15_000_000)
        )
    )
    orchestrator = ScoutingOrchestrator(llm_client=mock_llm, tools=ScoutingTools(service))

    resp = orchestrator.handle_query("Find me a U23 player under €15M")

    assert resp.status == "needs_clarification"
    assert "position_group" in resp.extracted_request.missing_mandatory_fields
    assert resp.ranked_players == []
    assert mock_llm.text_calls == 0


def test_orchestrator_returns_relaxation_suggestions_when_zero_eligible():
    service = _build_service()
    mock_llm = MockLLMClient(
        structured_response=ScoutingRequest(
            hard_constraints=HardConstraints(
                position_group="MF",
                max_age=23,
                max_transfer_budget_eur=2_000_000,  # Too low for all candidates
            )
        )
    )
    orchestrator = ScoutingOrchestrator(llm_client=mock_llm, tools=ScoutingTools(service))

    resp = orchestrator.handle_query("Find a U23 midfielder under €2M")

    assert resp.status == "no_results"
    assert resp.diagnostics is not None
    assert resp.diagnostics.eligible_count == 0
    assert len(resp.relaxation_suggestions) >= 1
    assert any("budget" in s.lower() for s in resp.relaxation_suggestions)
    assert mock_llm.text_calls == 0


def test_orchestrator_completed_search_grounds_llm_with_deterministic_payload():
    service = _build_service()
    # Deliberately omit position_group (only detailed_position="CM") and pass an invalid style to test guards
    mock_llm = MockLLMClient(
        structured_response=ScoutingRequest(
            hard_constraints=HardConstraints(
                detailed_position="CM",
                max_age=23,
                max_transfer_budget_eur=15_000_000,
                include_missing_market_value=True,
            ),
            soft_preferences=SoftPreferences(
                preferred_attributes=["passing", "nonexistent_attribute"],
                preferred_playing_style="nonexistent_style",
            ),
        ),
        text_response="Top candidate is Marco Valenti based on verified engine output.",
    )
    orchestrator = ScoutingOrchestrator(llm_client=mock_llm, tools=ScoutingTools(service))

    resp = orchestrator.handle_query("Find a U23 CM under €15M with strong passing")

    assert resp.status == "completed"
    assert resp.extracted_request.hard_constraints.position_group == "MF"
    assert resp.extracted_request.soft_preferences.preferred_playing_style is None
    assert resp.extracted_request.soft_preferences.preferred_attributes == ["passing"]
    assert len(resp.ranked_players) == 3
    assert resp.ranked_players[0].player.full_name == "Marco Valenti"
    assert len(resp.provenance) == 1
    assert resp.provenance[0].source_name == "test_agent_dataset"
    assert mock_llm.text_calls == 1
    assert mock_llm.last_text_prompt is not None

    # Verify serialized payload passed to LLM preserves null market_value_eur (never 0) and provenance
    assert "test_agent_dataset" in mock_llm.last_text_prompt
    assert '"market_value_eur": null' in mock_llm.last_text_prompt
    assert "Marco Valenti" in mock_llm.last_text_prompt


def test_gemini_client_raises_clear_error_without_api_key(monkeypatch):
    monkeypatch.setattr("src.agent.llm_client.settings.gemini_api_key", None)
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        GeminiClient(api_key=None)


def test_extracted_schema_has_no_additional_properties_for_gemini():
    from src.agent.requirement_extractor import _ExtractedScoutingRequest

    def _has_key(obj, target_keys: set[str]) -> bool:
        if isinstance(obj, dict):
            if any(k in target_keys for k in obj):
                return True
            return any(_has_key(v, target_keys) for v in obj.values())
        if isinstance(obj, list):
            return any(_has_key(v, target_keys) for v in obj)
        return False

    schema = _ExtractedScoutingRequest.model_json_schema()
    assert not _has_key(schema, {"additionalProperties", "additional_properties"})


def test_gemini_client_falls_back_on_503_unavailable():
    client = GeminiClient.__new__(GeminiClient)
    client.model_chain = ["gemini-3.5-flash-lite", "gemini-2.5-flash-lite"]
    client.model_name = "gemini-3.5-flash-lite"
    client.retry_delay_seconds = 0.0

    called_models: list[str] = []

    def fake_invoke(model: str) -> str:
        called_models.append(model)
        if model == "gemini-3.5-flash-lite":
            raise RuntimeError("503 UNAVAILABLE: high demand")
        return "fallback ok"

    result = client._call_with_fallback(fake_invoke)
    assert result == "fallback ok"
    assert client.model_name == "gemini-2.5-flash-lite"
    assert called_models == ["gemini-3.5-flash-lite", "gemini-3.5-flash-lite", "gemini-2.5-flash-lite"]


def test_orchestrator_handles_similar_to_player_replacement_flow():
    service = _build_service()
    mock_llm = MockLLMClient(
        structured_response=ScoutingRequest(
            hard_constraints=HardConstraints(max_age=23, max_transfer_budget_eur=15_000_000, min_minutes=450),
            similar_to_player_name="Valenti",
        ),
        text_response="Lucas Moreau is the closest statistical replacement for Marco Valenti.",
    )
    orchestrator = ScoutingOrchestrator(llm_client=mock_llm, tools=ScoutingTools(service))

    resp = orchestrator.handle_query("Find a U23 replacement for Valenti under €15M")

    assert resp.status == "completed"
    assert resp.target_player is not None
    assert resp.target_player.full_name == "Marco Valenti"
    assert len(resp.similar_players) >= 1
    assert resp.similar_players[0].player.full_name == "Lucas Moreau"
    assert mock_llm.text_calls == 1
    assert "Marco Valenti" in (mock_llm.last_text_prompt or "")
    assert "Lucas Moreau" in (mock_llm.last_text_prompt or "")
