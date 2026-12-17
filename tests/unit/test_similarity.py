from datetime import UTC, datetime

import pandas as pd
from sqlalchemy.orm import sessionmaker

from src.data_access.db import create_db_engine, init_db
from src.data_access.repositories import save_engineered_dataset
from src.processing.cleaner import clean_and_validate
from src.processing.feature_engineering import compute_features
from src.schemas.scouting_request import HardConstraints
from src.services.scouting_service import ScoutingService


def _build_similarity_service() -> tuple[ScoutingService, dict[str, int]]:
    engine = create_db_engine("sqlite:///:memory:")
    init_db(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    raw = pd.DataFrame([
        {
            # Target: high-volume box-to-box / ball-winning CM
            "full_name": "Target Midfielder", "age": 28, "nationality": "Cameroon", "current_club": "Napoli",
            "league": "Serie A", "position": "CM", "preferred_foot": "Right", "market_value_eur": 35_000_000,
            "minutes_played": 2400, "goals": 4, "assists": 4, "xg": 3.8, "xag": 3.5,
            "pass_completion_pct": 87.0, "progressive_passes": 110, "progressive_carries": 75,
            "key_passes": 28, "tackles": 72, "interceptions": 48, "recoveries": 180,
        },
        {
            # Very similar profile, younger and cheaper
            "full_name": "Close Replacement", "age": 22, "nationality": "France", "current_club": "Lens",
            "league": "Ligue 1", "position": "CM", "preferred_foot": "Right", "market_value_eur": 14_000_000,
            "minutes_played": 2250, "goals": 4, "assists": 3, "xg": 3.5, "xag": 3.1,
            "pass_completion_pct": 86.5, "progressive_passes": 105, "progressive_carries": 70,
            "key_passes": 26, "tackles": 68, "interceptions": 45, "recoveries": 170,
        },
        {
            # Very different profile: pure attacking playmaker with low defensive work
            "full_name": "Distant Playmaker", "age": 23, "nationality": "Spain", "current_club": "Villarreal",
            "league": "La Liga", "position": "AM", "preferred_foot": "Left", "market_value_eur": 12_000_000,
            "minutes_played": 2100, "goals": 12, "assists": 11, "xg": 10.5, "xag": 9.8,
            "pass_completion_pct": 81.0, "progressive_passes": 170, "progressive_carries": 110,
            "key_passes": 72, "tackles": 12, "interceptions": 8, "recoveries": 55,
        },
        {
            # Missing market value candidate
            "full_name": "Unpriced Talent", "age": 20, "nationality": "Italy", "current_club": "Bologna",
            "league": "Serie A", "position": "CM", "preferred_foot": "Right", "market_value_eur": None,
            "minutes_played": 1800, "goals": 3, "assists": 3, "xg": 2.7, "xag": 2.6,
            "pass_completion_pct": 86.0, "progressive_passes": 85, "progressive_carries": 58,
            "key_passes": 21, "tackles": 52, "interceptions": 35, "recoveries": 135,
        },
    ])

    cleaned = clean_and_validate(raw)
    featured = compute_features(cleaned)
    provenance = {
        "name": "similarity_test_csv",
        "source_type": "csv",
        "source_url": "memory",
        "last_updated_at": datetime.now(UTC).replace(tzinfo=None),
        "notes": "similarity unit test",
    }
    save_engineered_dataset(session, featured, provenance, season="2026-2027")
    service = ScoutingService(session=session)
    id_map = {c.player.full_name: c.player.player_id for c in service.list_candidates(season="2026-2027")}
    return service, id_map


def test_similarity_ranks_closest_profile_first():
    service, id_map = _build_similarity_service()
    target, similar, diag = service.find_similar_players(
        target_player_id=id_map["Target Midfielder"],
        season="2026-2027",
        top_k=5,
        same_position_group=True,
    )

    assert target.player.full_name == "Target Midfielder"
    assert diag.eligible_count == 3
    assert similar[0].player.full_name == "Close Replacement"
    assert similar[0].similarity_score > similar[-1].similarity_score
    assert similar[-1].player.full_name == "Distant Playmaker"
    assert all(s.player.player_id != target.player.player_id for s in similar)


def test_similarity_respects_budget_and_missing_market_value_flag():
    service, id_map = _build_similarity_service()
    constraints = HardConstraints(
        max_transfer_budget_eur=15_000_000,
        include_missing_market_value=False,
        min_minutes=450,
    )
    _, similar, diag = service.find_similar_players(
        target_player_id=id_map["Target Midfielder"],
        season="2026-2027",
        top_k=5,
        constraints=constraints,
    )

    names = [s.player.full_name for s in similar]
    assert "Unpriced Talent" not in names
    assert "Close Replacement" in names
    assert diag.dropped_by_constraint["missing_market_value"] == 1
