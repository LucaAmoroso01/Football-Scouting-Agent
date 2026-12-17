import yaml

from app.labels import (
    format_attribute,
    format_constraint,
    format_market_value,
    format_metric,
    format_percentile,
    format_playing_style,
    format_position_group,
)
from configs.settings import settings


def test_all_yaml_styles_and_attributes_format_without_underscores():
    with open(settings.configs_dir / "playing_styles.yaml", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    for style_key in cfg.get("playing_styles", {}):
        label = format_playing_style(style_key)
        assert "_" not in label
        assert label[0].isupper()

    for attr_key in cfg.get("attribute_to_feature", {}):
        label = format_attribute(attr_key)
        assert "_" not in label
        assert label[0].isupper()


def test_percentiles_constraints_and_value_formatters():
    for pct_key in (
        "pct_passing",
        "pct_progression",
        "pct_defensive",
        "pct_attacking",
        "pct_ball_retention",
        "pct_goalkeeping",
    ):
        label = format_percentile(pct_key)
        assert "_" not in label
        assert "pct" not in label.lower()

    for constraint_key in (
        "position_group",
        "detailed_position",
        "min_age",
        "max_age",
        "max_transfer_budget_eur",
        "missing_market_value",
        "min_minutes",
        "leagues",
        "nationalities",
    ):
        label = format_constraint(constraint_key)
        assert "_" not in label

    assert format_position_group("MF") == "Midfielder (MF)"
    assert format_market_value(None) == "N/A"
    assert format_market_value(12_500_000) == "€12.5M"
    assert format_market_value(750_000) == "€750K"
    assert format_metric(None) == "N/A"
    assert format_metric(0.456, 2) == "0.46"
