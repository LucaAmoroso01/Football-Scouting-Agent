from datetime import UTC, datetime

import pandas as pd
from sqlalchemy.orm import sessionmaker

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


def _build_in_memory_service() -> ScoutingService:
    engine = create_db_engine("sqlite:///:memory:")
    init_db(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    raw = pd.DataFrame([
        {
            "full_name": "Marco Valenti", "age": 21, "nationality": "Italy", "current_club": "Bologna",
            "league": "Serie A", "position": "CM", "preferred_foot": "Right", "market_value_eur": 12_000_000,
            "contract_expires": "2027-06-30",
            "minutes_played": 2160, "goals": 4, "assists": 7, "xg": 3.5, "xag": 6.1,
            "pass_completion_pct": 90.0, "progressive_passes": 150, "progressive_carries": 72,
            "key_passes": 48, "tackles": 38, "interceptions": 24, "recoveries": 130,
        },
        {
            "full_name": "Lucas Moreau", "age": 22, "nationality": "France", "current_club": "Lille",
            "league": "Ligue 1", "position": "CM", "preferred_foot": "Left", "market_value_eur": 14_500_000,
            "contract_expires": "2029-06-30",
            "minutes_played": 1980, "goals": 2, "assists": 3, "xg": 2.0, "xag": 3.1,
            "pass_completion_pct": 84.0, "progressive_passes": 95, "progressive_carries": 85,
            "key_passes": 25, "tackles": 78, "interceptions": 54, "recoveries": 195,
        },
        {
            "full_name": "Javi Ortega", "age": 26, "nationality": "Spain", "current_club": "Real Betis",
            "league": "La Liga", "position": "CM", "preferred_foot": "Right", "market_value_eur": 22_000_000,
            "minutes_played": 2520, "goals": 1, "assists": 3, "xg": 1.2, "xag": 2.9,
            "pass_completion_pct": 91.2, "progressive_passes": 165, "progressive_carries": 40,
            "key_passes": 22, "tackles": 70, "interceptions": 48, "recoveries": 190,
        },
        {
            "full_name": "Tomás Silva", "age": 19, "nationality": "Portugal", "current_club": "Braga",
            "league": "Primeira Liga", "position": "CM", "preferred_foot": "Right", "market_value_eur": None,
            "minutes_played": 600, "goals": 2, "assists": 1, "xg": 1.5, "xag": 1.0,
            "pass_completion_pct": 82.0, "progressive_passes": 30, "progressive_carries": 20,
            "key_passes": 10, "tackles": 15, "interceptions": 10, "recoveries": 40,
        },
        {
            "full_name": "Lorenzo Conti", "age": 24, "nationality": "Italy", "current_club": "Empoli",
            "league": "Serie A", "position": "GK", "preferred_foot": "Right", "market_value_eur": 8_000_000,
            "minutes_played": 2700, "pass_completion_pct": 78.0, "saves": 98, "save_pct": 76.5, "clean_sheets": 11,
        },
    ])

    cleaned = clean_and_validate(raw)
    featured = compute_features(cleaned)
    provenance = {
        "name": "test_engine_csv",
        "source_type": "csv",
        "source_url": "memory",
        "last_updated_at": datetime.now(UTC).replace(tzinfo=None),
        "notes": "engine test",
    }
    save_engineered_dataset(session, featured, provenance, season="2026-2027")
    return ScoutingService(session=session)


def test_cm_under23_budget_query_and_diagnostics():
    service = _build_in_memory_service()
    req = ScoutingRequest(
        hard_constraints=HardConstraints(
            position_group="MF",
            detailed_position="CM",
            max_age=23,
            max_transfer_budget_eur=15_000_000,
            min_minutes=450,
        ),
        soft_preferences=SoftPreferences(
            preferred_attributes=["passing", "technical_ability"],
            preferred_playing_style="technical_box_to_box",
        ),
    )

    ranked, diag = service.search_players(req)

    # Javi Ortega (26 anni) e Lorenzo Conti (GK) e Tomás Silva (valore mancante) esclusi
    assert diag.total_candidates == 5
    assert diag.eligible_count == 2
    assert diag.dropped_by_constraint["position_group"] == 1
    assert diag.dropped_by_constraint["max_age"] == 1
    assert diag.dropped_by_constraint["missing_market_value"] == 1

    assert [r.player.full_name for r in ranked] == ["Marco Valenti", "Lucas Moreau"]
    assert ranked[0].rank == 1
    assert 0.0 <= ranked[0].compatibility_score <= 100.0
    assert len(ranked[0].provenance) == 1


def test_include_missing_market_value_flag():
    service = _build_in_memory_service()
    req = ScoutingRequest(
        hard_constraints=HardConstraints(
            position_group="MF",
            max_age=23,
            max_transfer_budget_eur=15_000_000,
            include_missing_market_value=True,
        )
    )
    ranked, diag = service.search_players(req)
    names = {r.player.full_name for r in ranked}
    assert "Tomás Silva" in names
    assert diag.eligible_count == 3

    silva = next(r for r in ranked if r.player.full_name == "Tomás Silva")
    assert any("Market value unavailable" in w for w in silva.warnings)


def test_custom_weights_change_ranking_order():
    service = _build_in_memory_service()
    req_def = ScoutingRequest(
        hard_constraints=HardConstraints(position_group="MF", max_age=23, max_transfer_budget_eur=15_000_000),
        soft_preferences=SoftPreferences(custom_weights={"pct_defensive": 1.0}),
    )
    ranked_def, _ = service.search_players(req_def)
    # Lucas Moreau ha metriche difensive nettamente superiori a Marco Valenti
    assert ranked_def[0].player.full_name == "Lucas Moreau"


def test_goalkeeper_uses_gk_weights():
    service = _build_in_memory_service()
    req_gk = ScoutingRequest(hard_constraints=HardConstraints(position_group="GK"))
    ranked_gk, _ = service.search_players(req_gk)
    assert len(ranked_gk) == 1
    assert "pct_goalkeeping" in ranked_gk[0].score_breakdown


def test_contract_expiry_filter_excludes_long_and_missing_contracts():
    service = _build_in_memory_service()
    req = ScoutingRequest(
        hard_constraints=HardConstraints(
            position_group="MF",
            contract_expires_before_year=2027,
            min_minutes=450,
        )
    )
    ranked, diag = service.search_players(req)
    assert [r.player.full_name for r in ranked] == ["Marco Valenti"]
    assert diag.dropped_by_constraint["contract_expires"] == 3