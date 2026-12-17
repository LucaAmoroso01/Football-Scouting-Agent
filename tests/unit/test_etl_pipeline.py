from datetime import UTC, datetime

import pandas as pd
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from src.data_access.db import create_db_engine, init_db
from src.data_access.models import Player, PlayerEngineeredFeature, PlayerSeasonStat
from src.data_access.repositories import save_engineered_dataset
from src.processing.cleaner import clean_and_validate, normalize_name
from src.processing.feature_engineering import compute_features


def _sample_dataframe() -> pd.DataFrame:
    return pd.DataFrame([
        {
            "full_name": "Nicolò Barella", "age": 26, "position": "CM", "market_value_eur": 75_000_000,
            "minutes_played": 1800, "goals": 4, "assists": 6, "xg": 3.0, "xag": 5.0,
            "pass_completion_pct": 88.0, "progressive_passes": 100, "progressive_carries": 60,
            "key_passes": 40, "tackles": 40, "interceptions": 20, "recoveries": 120,
        },
        {
            "full_name": "Giovane Promessa", "age": 19, "position": "CM", "market_value_eur": None,
            "minutes_played": 180, "goals": 2, "assists": 0, "xg": 0.8, "xag": 0.2,
            "pass_completion_pct": 80.0, "progressive_passes": 10, "progressive_carries": 5,
            "key_passes": 2, "tackles": 4, "interceptions": 2, "recoveries": 10,
        },
        {
            "full_name": "Portiere Uno", "age": 25, "position": "GK", "market_value_eur": 10_000_000,
            "minutes_played": 2700, "pass_completion_pct": 79.0, "saves": 90, "save_pct": 75.0, "clean_sheets": 12,
        },
    ])


def test_name_normalization_and_missing_market_value():
    assert normalize_name("  Nicolò   Barella ") == "nicolo barella"
    cleaned = clean_and_validate(_sample_dataframe())
    young = cleaned[cleaned["full_name"] == "Giovane Promessa"].iloc[0]
    assert pd.isna(young["market_value_eur"])
    assert young["primary_position"] == "MF"
    assert young["detailed_position"] == "CM"


def test_per90_low_sample_and_position_percentiles():
    cleaned = clean_and_validate(_sample_dataframe())
    feat = compute_features(cleaned, min_minutes_threshold=450)

    barella = feat[feat["full_name"] == "Nicolò Barella"].iloc[0]
    young = feat[feat["full_name"] == "Giovane Promessa"].iloc[0]
    gk = feat[feat["full_name"] == "Portiere Uno"].iloc[0]

    # 1800 min = 20 partite da 90' -> 4 gol = 0.20 gol/90, (40+20) tackles+int = 3.00/90
    assert pytest.approx(barella["goals_p90"], abs=1e-4) == 0.20
    assert pytest.approx(barella["tackles_int_p90"], abs=1e-4) == 3.00
    assert bool(barella["is_low_sample"]) is False
    assert bool(young["is_low_sample"]) is True

    # pct_goalkeeping deve esistere solo per GK
    assert pd.isna(barella["pct_goalkeeping"])
    assert gk["pct_goalkeeping"] == 100.0


def test_full_etl_persistence_to_sqlite():
    engine = create_db_engine("sqlite:///:memory:")
    init_db(engine)
    Session = sessionmaker(bind=engine)

    cleaned = clean_and_validate(_sample_dataframe())
    feat = compute_features(cleaned)
    provenance = {
        "name": "unit_test_csv",
        "source_type": "csv",
        "source_url": "memory",
        "last_updated_at": datetime.now(UTC).replace(tzinfo=None),
        "notes": "test",
    }

    with Session() as session:
        count = save_engineered_dataset(session, feat, provenance, season="2025-2026")
        assert count == 3
        assert session.scalar(select(func.count(Player.player_id))) == 3
        assert session.scalar(select(func.count(PlayerSeasonStat.stat_id))) == 3
        assert session.scalar(select(func.count(PlayerEngineeredFeature.feature_id))) == 3