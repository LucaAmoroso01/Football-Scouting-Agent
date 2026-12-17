from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.data_access.models import Player, PlayerEngineeredFeature, PlayerSeasonStat
from src.data_access.repositories import upsert_data_source
from src.processing.cleaner import normalize_name
from src.processing.feature_engineering import compute_features

LEAGUE_NORMALIZATION: dict[str, str] = {
    "laliga": "la liga",
    "la liga": "la liga",
    "serie a (itália)": "serie a",
    "serie a (italia)": "serie a",
    "serie a": "serie a",
    "premier league": "premier league",
    "ligue 1": "ligue 1",
    "bundesliga": "bundesliga",
}


def _normalize_league(raw: Any) -> str:
    if pd.isna(raw):
        return ""
    key = str(raw).strip().lower()
    return LEAGUE_NORMALIZATION.get(key, key)


def aggregate_match_stats_csv(csv_path: str | Path) -> pd.DataFrame:
    """Aggregate match-by-match Sofascore Top 5 League stats into player-level season rates."""
    df = pd.read_csv(csv_path)
    if "jogador" not in df.columns or "minutos_jogados" not in df.columns:
        raise ValueError("Match stats CSV must contain 'jogador' and 'minutos_jogados' columns.")

    work = df.copy()
    work["minutos_jogados"] = pd.to_numeric(work["minutos_jogados"], errors="coerce")
    work = work[work["minutos_jogados"].notna() & (work["minutos_jogados"] > 0)].copy()

    work["normalized_name"] = work["jogador"].apply(normalize_name)
    work["league_norm"] = work["campeonato"].apply(_normalize_league) if "campeonato" in work.columns else ""

    numeric_cols = [
        "passes",
        "passes_certos",
        "passes_decisivos",
        "accurate_opposition_half_passes",
        "progressive_ball_carries_count",
        "xg",
        "xa",
        "ball_recovery",
        "desarmes",
    ]
    for col in numeric_cols:
        if col in work.columns:
            work[col] = pd.to_numeric(work[col], errors="coerce").fillna(0.0)
        else:
            work[col] = 0.0

    grouped = (
        work.groupby(["normalized_name", "league_norm"], as_index=False)
        .agg(
            ss_minutes=("minutos_jogados", "sum"),
            passes_attempted=("passes", "sum"),
            passes_completed=("passes_certos", "sum"),
            key_passes=("passes_decisivos", "sum"),
            progressive_passes=("accurate_opposition_half_passes", "sum"),
            progressive_carries=("progressive_ball_carries_count", "sum"),
            xg=("xg", "sum"),
            xag=("xa", "sum"),
            recoveries=("ball_recovery", "sum"),
            tackles=("desarmes", "sum"),
        )
    )

    # Pass completion percentage (None/NaN when no passes attempted)
    grouped["pass_completion_pct"] = grouped.apply(
        lambda r: (100.0 * r["passes_completed"] / r["passes_attempted"]) if r["passes_attempted"] > 0 else float("nan"),
        axis=1,
    )
    return grouped


def enrich_season_with_match_stats(
    session: Session,
    csv_path: str | Path,
    season: str = "2026-2027",
    source_name: str = "Sofascore Top 5 Player Match Stats 2026-2027",
) -> int:
    """Enrich PlayerSeasonStat with passing, progression, ball retention, xG/xAG, and recoveries,
    then recompute all cohort percentiles in PlayerEngineeredFeature.
    """
    path = Path(csv_path)
    if not path.exists():
        raise FileNotFoundError(f"Match stats CSV not found: {path}")

    agg = aggregate_match_stats_csv(path)
    if agg.empty:
        return 0

    mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC).replace(tzinfo=None)
    upsert_data_source(
        session,
        {
            "name": source_name,
            "source_type": "csv",
            "source_url": str(path),
            "last_updated_at": mtime,
            "notes": (
                "Match-by-match Top 5 League enrichment (Victor Ramos / Sofascore 2026-2027) "
                "for pass completion %, key passes, opposition-half passes, progressive carries, xG, xAG, and recoveries."
            ),
        },
    )

    by_name_league = {
        (row["normalized_name"], row["league_norm"]): row
        for row in agg.to_dict(orient="records")
    }
    name_counts = agg["normalized_name"].value_counts()
    unique_names = set(name_counts[name_counts == 1].index)
    by_unique_name = {
        row["normalized_name"]: row
        for row in agg[agg["normalized_name"].isin(unique_names)].to_dict(orient="records")
    }

    rows = session.execute(
        select(Player, PlayerSeasonStat)
        .join(PlayerSeasonStat, Player.player_id == PlayerSeasonStat.player_id)
        .where(PlayerSeasonStat.season == season)
    ).all()

    matched_count = 0
    recompute_records: list[dict[str, Any]] = []

    for player, stat in rows:
        league_key = _normalize_league(player.league)
        ms = by_name_league.get((player.normalized_name, league_key)) or by_unique_name.get(
            player.normalized_name
        )

        if ms is not None and ms["ss_minutes"] > 0 and stat.minutes_played > 0:
            # Scale count stats to stat.minutes_played so per-90' rates remain exact
            scale = stat.minutes_played / float(ms["ss_minutes"])

            if pd.notna(ms["pass_completion_pct"]):
                stat.pass_completion_pct = round(float(ms["pass_completion_pct"]), 2)
                stat.passes_completed = int(round(float(ms["passes_completed"]) * scale))
                stat.passes_attempted = int(round(float(ms["passes_attempted"]) * scale))

            stat.key_passes = int(round(float(ms["key_passes"]) * scale))
            stat.progressive_passes = int(round(float(ms["progressive_passes"]) * scale))
            stat.progressive_carries = int(round(float(ms["progressive_carries"]) * scale))
            stat.xg = round(float(ms["xg"]) * scale, 3)
            stat.xag = round(float(ms["xag"]) * scale, 3)
            stat.recoveries = int(round(float(ms["recoveries"]) * scale))
            if stat.tackles is None:
                stat.tackles = int(round(float(ms["tackles"]) * scale))

            matched_count += 1

        recompute_records.append(
            {
                "player_id": player.player_id,
                "primary_position": player.primary_position,
                "minutes_played": stat.minutes_played,
                "goals": stat.goals,
                "assists": stat.assists,
                "xg": stat.xg,
                "xag": stat.xag,
                "pass_completion_pct": stat.pass_completion_pct,
                "progressive_passes": stat.progressive_passes,
                "progressive_carries": stat.progressive_carries,
                "key_passes": stat.key_passes,
                "tackles": stat.tackles,
                "tackles_won": stat.tackles_won,
                "interceptions": stat.interceptions,
                "recoveries": stat.recoveries,
                "save_pct": stat.save_pct,
                "clean_sheets": stat.clean_sheets,
            }
        )

    if matched_count > 0 and recompute_records:
        featured_df = compute_features(pd.DataFrame(recompute_records))
        feat_by_pid = {int(r["player_id"]): r for r in featured_df.to_dict(orient="records")}

        existing_feats = session.scalars(
            select(PlayerEngineeredFeature).where(PlayerEngineeredFeature.season == season)
        ).all()
        for feat_obj in existing_feats:
            rec = feat_by_pid.get(feat_obj.player_id)
            if not rec:
                continue
            for col in (
                "goals_p90",
                "assists_p90",
                "xg_p90",
                "xag_p90",
                "prg_passes_p90",
                "prg_carries_p90",
                "key_passes_p90",
                "tackles_int_p90",
                "recoveries_p90",
                "pct_passing",
                "pct_progression",
                "pct_defensive",
                "pct_attacking",
                "pct_ball_retention",
                "pct_goalkeeping",
            ):
                val = rec.get(col)
                setattr(feat_obj, col, None if pd.isna(val) else float(val))

    session.commit()
    return matched_count
