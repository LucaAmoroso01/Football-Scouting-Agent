from __future__ import annotations

import codecs
import json
import re
import time
from datetime import UTC, datetime
from typing import Any

import pandas as pd
import requests
from sqlalchemy import select
from sqlalchemy.orm import Session

from configs.settings import settings
from src.data_access.base_provider import BaseDataProvider
from src.data_access.models import Player, PlayerEngineeredFeature, PlayerSeasonStat
from src.data_access.repositories import upsert_data_source
from src.processing.cleaner import normalize_name
from src.processing.feature_engineering import compute_features

UNDERSTAT_LEAGUES: dict[str, str] = {
    "EPL": "Premier League",
    "La_liga": "La Liga",
    "Bundesliga": "Bundesliga",
    "Serie_A": "Serie A",
    "Ligue_1": "Ligue 1",
}

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
}


def _parse_understat_players_json(html_text: str) -> list[dict[str, Any]]:
    """Extract and decode the embedded playersData JSON array from an Understat league page."""
    match = re.search(r"var\s+playersData\s*=\s*JSON\.parse\('(.+?)'\)", html_text)
    if not match:
        raise ValueError("Unable to locate playersData JSON block in Understat response.")
    decoded = codecs.decode(match.group(1), "unicode_escape")
    data = json.loads(decoded)
    if not isinstance(data, list):
        raise ValueError("Understat playersData payload is not a list.")
    return data


def _parse_tm_market_value(raw_val: Any) -> int | None:
    """Parse Transfermarkt API marketValue (int or string like '€18.00m' / '€750k') into int EUR."""
    if raw_val is None:
        return None
    if isinstance(raw_val, (int, float)):
        val = int(round(float(raw_val)))
        return val if val > 0 else None
    text = str(raw_val).strip().lower().replace("€", "").replace(",", ".").replace(" ", "")
    if not text or text in {"-", "n/a", "none"}:
        return None
    try:
        if text.endswith("m"):
            return int(round(float(text[:-1]) * 1_000_000))
        if text.endswith("k"):
            return int(round(float(text[:-1]) * 1_000))
        val = int(round(float(text)))
        return val if val > 0 else None
    except ValueError:
        return None


class UnderstatProvider(BaseDataProvider):
    """Fetches Top-5 League player xG, xA, and key_passes from Understat."""

    def __init__(
        self,
        season_start_year: int = 2026,
        leagues: list[str] | None = None,
        timeout: int = 20,
        http_get=None,
    ) -> None:
        self.season_start_year = season_start_year
        self.leagues = leagues or list(UNDERSTAT_LEAGUES.keys())
        self.timeout = timeout
        self._http_get = http_get or requests.get
        self._fetched_at = datetime.now(UTC).replace(tzinfo=None)

    def load_raw_data(self) -> pd.DataFrame:
        rows: list[dict[str, Any]] = []
        for league_slug in self.leagues:
            url = f"https://understat.com/league/{league_slug}/{self.season_start_year}"
            resp = self._http_get(url, headers=DEFAULT_HEADERS, timeout=self.timeout)
            resp.raise_for_status()
            players_json = _parse_understat_players_json(resp.text)
            league_name = UNDERSTAT_LEAGUES.get(league_slug, league_slug)
            for item in players_json:
                rows.append(
                    {
                        "full_name": item.get("player_name"),
                        "normalized_name": normalize_name(item.get("player_name", "")),
                        "league": league_name,
                        "current_club": item.get("team_title"),
                        "minutes_played": pd.to_numeric(item.get("time"), errors="coerce"),
                        "goals": pd.to_numeric(item.get("goals"), errors="coerce"),
                        "assists": pd.to_numeric(item.get("assists"), errors="coerce"),
                        "xg": pd.to_numeric(item.get("xG"), errors="coerce"),
                        "xag": pd.to_numeric(item.get("xA"), errors="coerce"),
                        "shots": pd.to_numeric(item.get("shots"), errors="coerce"),
                        "key_passes": pd.to_numeric(item.get("key_passes"), errors="coerce"),
                    }
                )

        self._fetched_at = datetime.now(UTC).replace(tzinfo=None)
        return pd.DataFrame(rows)

    def get_provenance(self) -> dict:
        season_label = f"{self.season_start_year}-{self.season_start_year + 1}"
        return {
            "name": f"Understat Top 5 Leagues {season_label}",
            "source_type": "api",
            "source_url": f"https://understat.com/league/EPL/{self.season_start_year}",
            "last_updated_at": self._fetched_at,
            "notes": "Enrichment source for xG, xA (xAG), shots, and key passes across Europe's Top 5 leagues.",
        }


def enrich_season_with_understat(
    session: Session,
    understat_df: pd.DataFrame,
    provenance: dict,
    season: str = "2026-2027",
) -> int:
    """Merge Understat xG/xAG/key_passes into existing PlayerSeasonStat rows and recompute cohort features."""
    if understat_df.empty:
        return 0

    upsert_data_source(session, provenance)

    # Index Understat by (normalized_name, league_lower) and fallback by unique normalized_name
    us = understat_df.copy()
    if "normalized_name" not in us.columns:
        us["normalized_name"] = us["full_name"].apply(normalize_name)
    us["_league_norm"] = us["league"].fillna("").astype(str).str.strip().str.lower()
    us_dedup = us.sort_values("minutes_played", ascending=False).drop_duplicates(
        subset=["normalized_name", "_league_norm"], keep="first"
    )
    by_name_league = {
        (row["normalized_name"], row["_league_norm"]): row
        for row in us_dedup.to_dict(orient="records")
    }
    name_counts = us_dedup["normalized_name"].value_counts()
    unique_names = set(name_counts[name_counts == 1].index)
    by_unique_name = {
        row["normalized_name"]: row
        for row in us_dedup[us_dedup["normalized_name"].isin(unique_names)].to_dict(orient="records")
    }

    rows = session.execute(
        select(Player, PlayerSeasonStat)
        .join(PlayerSeasonStat, Player.player_id == PlayerSeasonStat.player_id)
        .where(PlayerSeasonStat.season == season)
    ).all()

    matched_count = 0
    recompute_records: list[dict[str, Any]] = []

    for player, stat in rows:
        league_key = (player.league or "").strip().lower()
        us_row = by_name_league.get((player.normalized_name, league_key)) or by_unique_name.get(
            player.normalized_name
        )
        if us_row is not None:
            if pd.notna(us_row.get("xg")):
                stat.xg = float(us_row["xg"])
            if pd.notna(us_row.get("xag")):
                stat.xag = float(us_row["xag"])
            if pd.notna(us_row.get("key_passes")):
                stat.key_passes = int(round(float(us_row["key_passes"])))
            if stat.shots is None and pd.notna(us_row.get("shots")):
                stat.shots = int(round(float(us_row["shots"])))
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


class TransfermarktAPIProvider:
    """REST client for open-source transfermarkt-api (e.g. felipeall/transfermarkt-api).

    Refreshes live market values without ever replacing missing/failed lookups with 0.
    """

    def __init__(
        self,
        base_url: str | None = None,
        timeout: int = 12,
        http_get=None,
    ) -> None:
        self.base_url = (base_url or settings.transfermarkt_api_url).rstrip("/")
        self.timeout = timeout
        self._http_get = http_get or requests.get

    def fetch_player_market_value(
        self,
        full_name: str,
        age: int | None = None,
    ) -> int | None:
        """Search transfermarkt-api for a player and return integer EUR market value (or None)."""
        # Use ASCII-normalized name first because transfermarkt-api search handles ASCII more reliably than accents
        target_norm = normalize_name(full_name)
        queries = list(dict.fromkeys([target_norm, full_name.strip()]))
        results: list[dict[str, Any]] = []
        for q in queries:
            search_url = f"{self.base_url}/players/search/{requests.utils.quote(q)}"
            resp = None
            for attempt in range(2):
                resp = self._http_get(search_url, headers=DEFAULT_HEADERS, timeout=self.timeout)
                if getattr(resp, "status_code", 200) in (429, 502, 503, 504) and attempt == 0:
                    time.sleep(2.0)
                    continue
                break
            assert resp is not None
            resp.raise_for_status()
            payload = resp.json()
            results = payload.get("results", []) if isinstance(payload, dict) else []
            if results:
                break
        if not results:
            return None

        best_match = None
        for item in results:
            item_norm = normalize_name(item.get("name", ""))
            item_age = item.get("age")
            if item_norm == target_norm:
                if age is None or item_age is None or abs(int(item_age) - int(age)) <= 1:
                    best_match = item
                    break
        if best_match is None:
            best_match = results[0]

        mv = _parse_tm_market_value(best_match.get("marketValue"))
        if mv is not None:
            return mv

        # Fallback: query /players/{id}/market_value if search result omitted marketValue
        tm_id = best_match.get("id")
        if not tm_id:
            return None
        mv_url = f"{self.base_url}/players/{tm_id}/market_value"
        mv_resp = self._http_get(mv_url, headers=DEFAULT_HEADERS, timeout=self.timeout)
        mv_resp.raise_for_status()
        mv_payload = mv_resp.json()
        return _parse_tm_market_value(mv_payload.get("marketValue") if isinstance(mv_payload, dict) else None)

    def get_provenance(self) -> dict:
        return {
            "name": "Transfermarkt Live API (transfermarkt-api)",
            "source_type": "api",
            "source_url": self.base_url,
            "last_updated_at": datetime.now(UTC).replace(tzinfo=None),
            "notes": "On-demand live market value refresh via open-source transfermarkt-api.",
        }

    def refresh_players(self, session: Session, player_ids: list[int]) -> dict[int, int | None]:
        """Refresh market_value_eur in SQLite for the specified player_ids."""
        updated: dict[int, int | None] = {}
        any_updated = False
        players = session.scalars(select(Player).where(Player.player_id.in_(player_ids))).all()
        for player in players:
            try:
                mv = self.fetch_player_market_value(player.full_name, age=player.age)
            except Exception:
                mv = None
            updated[player.player_id] = mv
            if mv is not None:
                player.market_value_eur = mv
                any_updated = True

        if any_updated:
            upsert_data_source(session, self.get_provenance())
            session.commit()
        return updated
