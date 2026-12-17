import numpy as np
import pandas as pd

from configs.settings import settings


def _safe_per90(series: pd.Series, nineties: pd.Series) -> pd.Series:
    return np.where(nineties > 0, series / nineties, np.nan)


def _group_percentile(df: pd.DataFrame, col: str) -> pd.Series:
    """Calcola il percentile (0-100) all'interno di ciascun gruppo di ruolo."""
    if col not in df.columns:
        return pd.Series(np.nan, index=df.index)
    return df.groupby("primary_position")[col].rank(pct=True, na_option="keep") * 100.0


def _composite_percentile(df: pd.DataFrame, cols: list[str]) -> pd.Series:
    """Media dei percentili di ruolo disponibili per un insieme di metriche."""
    pct_frame = pd.DataFrame({c: _group_percentile(df, c) for c in cols}, index=df.index)
    return pct_frame.mean(axis=1, skipna=True)


def compute_features(
    df: pd.DataFrame,
    min_minutes_threshold: int | None = None,
) -> pd.DataFrame:
    """Arricchisce il DataFrame pulito con statistiche per 90' e percentili per ruolo."""
    threshold = min_minutes_threshold if min_minutes_threshold is not None else settings.min_minutes_threshold
    feat = df.copy()

    feat["ninety_mins"] = feat["minutes_played"] / 90.0
    feat["is_low_sample"] = feat["minutes_played"] < threshold

    # Metriche per 90 minuti
    per90_sources = {
        "goals_p90": "goals",
        "assists_p90": "assists",
        "xg_p90": "xg",
        "xag_p90": "xag",
        "prg_passes_p90": "progressive_passes",
        "prg_carries_p90": "progressive_carries",
        "key_passes_p90": "key_passes",
        "recoveries_p90": "recoveries",
    }
    for target_col, src_col in per90_sources.items():
        if src_col in feat.columns:
            feat[target_col] = _safe_per90(feat[src_col], feat["ninety_mins"])
        else:
            feat[target_col] = np.nan

    # tackles_int_p90 = (tackles [or tackles_won fallback] + interceptions) per 90'
    tackle_col = None
    if "tackles" in feat.columns and feat["tackles"].notna().any():
        tackle_col = "tackles"
    elif "tackles_won" in feat.columns and feat["tackles_won"].notna().any():
        tackle_col = "tackles_won"

    if tackle_col is not None or "interceptions" in feat.columns:
        tackles = feat[tackle_col].fillna(0) if tackle_col is not None else 0
        interceptions = feat["interceptions"].fillna(0) if "interceptions" in feat.columns else 0
        both_missing = (
            (feat[tackle_col].isna() if tackle_col is not None else True)
            & (feat["interceptions"].isna() if "interceptions" in feat.columns else True)
        )
        combined = np.where(both_missing, np.nan, tackles + interceptions)
        feat["tackles_int_p90"] = _safe_per90(pd.Series(combined, index=feat.index), feat["ninety_mins"])
    else:
        feat["tackles_int_p90"] = np.nan

    # Percentili compositi per gruppo di ruolo (0.0 - 100.0)
    feat["pct_passing"] = _composite_percentile(feat, ["pass_completion_pct", "key_passes_p90", "prg_passes_p90"])
    feat["pct_progression"] = _composite_percentile(feat, ["prg_passes_p90", "prg_carries_p90"])
    feat["pct_defensive"] = _composite_percentile(feat, ["tackles_int_p90", "recoveries_p90"])
    feat["pct_attacking"] = _composite_percentile(feat, ["goals_p90", "assists_p90", "xg_p90", "xag_p90"])
    feat["pct_ball_retention"] = _composite_percentile(feat, ["pass_completion_pct"])

    # pct_goalkeeping valorizzato solo per i portieri (GK)
    gk_pct = _composite_percentile(feat, ["save_pct", "clean_sheets"])
    feat["pct_goalkeeping"] = np.where(feat["primary_position"] == "GK", gk_pct, np.nan)

    return feat