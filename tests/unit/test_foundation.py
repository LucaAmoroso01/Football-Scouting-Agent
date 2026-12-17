import pytest
import yaml
from sqlalchemy import inspect

from configs.settings import settings
from src.data_access.db import create_db_engine, init_db
from src.schemas.scouting_request import HardConstraints, ScoutingRequest


def test_position_weights_sum_to_one():
    with open(settings.configs_dir / "position_weights.yaml", encoding="utf-8") as f:
        weights = yaml.safe_load(f)

    assert set(weights.keys()) == {"GK", "DF", "MF", "FW"}
    for position, metrics in weights.items():
        total = sum(metrics.values())
        assert pytest.approx(total, abs=1e-6) == 1.0, f"Somma pesi errata per {position}: {total}"


def test_scouting_request_validation():
    req = ScoutingRequest(
        hard_constraints=HardConstraints(position_group="MF", max_age=23, max_transfer_budget_eur=15_000_000)
    )
    assert req.is_complete() is True

    incomplete = ScoutingRequest(hard_constraints=HardConstraints(max_age=23))
    assert incomplete.is_complete() is False

    with pytest.raises(ValueError, match="min_age"):
        HardConstraints(min_age=28, max_age=21)


def test_sqlite_schema_creation():
    test_engine = create_db_engine("sqlite:///:memory:")
    init_db(test_engine)

    inspector = inspect(test_engine)
    tables = set(inspector.get_table_names())
    expected = {
        "data_sources",
        "players",
        "player_season_stats",
        "player_engineered_features",
        "shortlists",
        "shortlist_items",
        "scouting_reports",
        "user_feedback",
    }
    assert expected.issubset(tables)