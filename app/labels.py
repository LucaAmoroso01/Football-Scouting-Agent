"""Centralized human-readable display labels for the Scouting UI.

Canonical internal keys (e.g. ``deep_lying_playmaker``, ``pct_ball_retention``)
remain unchanged in the deterministic engine and configs; this module formats
them cleanly for presentation.
"""

from __future__ import annotations

POSITION_GROUP_LABELS: dict[str, str] = {
    "GK": "Goalkeeper (GK)",
    "DF": "Defender (DF)",
    "MF": "Midfielder (MF)",
    "FW": "Forward (FW)",
}

DETAILED_POSITION_LABELS: dict[str, str] = {
    "GK": "Goalkeeper (GK)",
    "CB": "Center Back (CB)",
    "LB": "Left Back (LB)",
    "RB": "Right Back (RB)",
    "LWB": "Left Wing-Back (LWB)",
    "RWB": "Right Wing-Back (RWB)",
    "DM": "Defensive Midfielder (DM)",
    "CM": "Central Midfielder (CM)",
    "AM": "Attacking Midfielder (AM)",
    "LM": "Left Midfielder (LM)",
    "RM": "Right Midfielder (RM)",
    "LW": "Left Winger (LW)",
    "RW": "Right Winger (RW)",
    "SS": "Second Striker (SS)",
    "ST": "Striker (ST)",
    "CF": "Center Forward (CF)",
    "DF": "Defender (Unspecified)",
    "MF": "Midfielder (Unspecified)",
    "FW": "Forward (Unspecified)",
}

PLAYING_STYLE_LABELS: dict[str, str] = {
    "shot_stopper": "Shot Stopper",
    "sweeper_keeper": "Sweeper Keeper",
    "stopper_defender": "Stopper Defender",
    "ball_playing_defender": "Ball-Playing Defender",
    "defensive_fullback": "Defensive Full-Back",
    "attacking_fullback": "Attacking Full-Back",
    "ball_winning_midfielder": "Ball-Winning Midfielder",
    "deep_lying_playmaker": "Deep-Lying Playmaker",
    "technical_box_to_box": "Technical Box-to-Box",
    "attacking_playmaker": "Attacking Playmaker",
    "clinical_striker": "Clinical Striker",
    "complete_forward": "Complete Forward",
    "inverted_winger": "Inverted Winger",
    "creative_winger": "Creative Winger",
}

ATTRIBUTE_LABELS: dict[str, str] = {
    "passing": "Passing",
    "playmaking": "Playmaking",
    "creativity": "Creativity",
    "vision": "Vision",
    "technical_ability": "Technical Ability",
    "ball_retention": "Ball Retention",
    "press_resistance": "Press Resistance",
    "ball_control": "Ball Control",
    "progression": "Progression",
    "ball_carrying": "Ball Carrying",
    "dribbling": "Dribbling",
    "verticality": "Verticality",
    "defensive_contribution": "Defensive Contribution",
    "tackling": "Tackling",
    "interceptions": "Interceptions",
    "ball_recovery": "Ball Recovery",
    "finishing": "Finishing",
    "goalscoring": "Goalscoring",
    "offensive_threat": "Offensive Threat",
    "attacking_output": "Attacking Output",
    "shot_stopping": "Shot Stopping",
    "goalkeeping": "Goalkeeping",
}

PERCENTILE_LABELS: dict[str, str] = {
    "pct_passing": "Passing & Distribution",
    "pct_progression": "Ball Progression",
    "pct_defensive": "Defensive Actions",
    "pct_attacking": "Attacking Output",
    "pct_ball_retention": "Ball Retention",
    "pct_goalkeeping": "Goalkeeping",
}

CONSTRAINT_LABELS: dict[str, str] = {
    "position_group": "Position Group",
    "detailed_position": "Specific Role",
    "min_age": "Minimum Age",
    "max_age": "Maximum Age",
    "max_transfer_budget_eur": "Transfer Budget Cap",
    "missing_market_value": "Unknown Market Value",
    "min_minutes": "Minimum Minutes Played",
    "leagues": "League Filter",
    "nationalities": "Nationality Filter",
    "contract_expires": "Contract Expiry Cap",
}


def _fallback_title(key: str) -> str:
    return key.removeprefix("pct_").replace("_", " ").strip().title()


def format_position_group(code: str) -> str:
    return POSITION_GROUP_LABELS.get(code, code)


def format_detailed_position(code: str | None) -> str:
    if not code or code == "All":
        return "All Roles"
    return DETAILED_POSITION_LABELS.get(code.upper(), code.upper())


def format_playing_style(key: str | None) -> str:
    if not key or key == "None":
        return "Any Style"
    return PLAYING_STYLE_LABELS.get(key, _fallback_title(key))


def format_attribute(key: str) -> str:
    return ATTRIBUTE_LABELS.get(key, _fallback_title(key))


def format_percentile(key: str) -> str:
    return PERCENTILE_LABELS.get(key, _fallback_title(key))


def format_constraint(key: str) -> str:
    return CONSTRAINT_LABELS.get(key, _fallback_title(key))


def format_market_value(value: int | None) -> str:
    if value is None:
        return "N/A"
    if value >= 1_000_000:
        return f"€{value / 1_000_000:.1f}M"
    if value >= 1_000:
        return f"€{value / 1_000:.0f}K"
    return f"€{value}"


def format_metric(value: float | None, decimals: int = 2) -> str:
    if value is None:
        return "N/A"
    return f"{value:.{decimals}f}"
