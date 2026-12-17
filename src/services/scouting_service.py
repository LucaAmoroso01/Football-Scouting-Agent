from sqlalchemy import select
from sqlalchemy.orm import Session

from src.data_access.models import (
    DataSource,
    Player,
    PlayerEngineeredFeature,
    PlayerSeasonStat,
)
from src.engine.eligibility import CandidateRecord, EligibilityFilter
from src.engine.scorer import WeightedScorer
from src.engine.similarity import PlayerSimilarityEngine
from src.schemas.player import (
    DataProvenance,
    EligibilityDiagnostics,
    PlayerMetricsSnapshot,
    PlayerProfile,
    RankedPlayer,
    SimilarPlayer,
)
from src.schemas.scouting_request import HardConstraints, ScoutingRequest

PERCENTILE_COLUMNS = (
    "pct_passing",
    "pct_progression",
    "pct_defensive",
    "pct_attacking",
    "pct_ball_retention",
    "pct_goalkeeping",
)


class ScoutingService:
    """Facade deterministica usata da Streamlit, FastAPI e dai tool dell'agente Gemini."""

    def __init__(
        self,
        session: Session,
        eligibility_filter: EligibilityFilter | None = None,
        scorer: WeightedScorer | None = None,
        similarity_engine: PlayerSimilarityEngine | None = None,
    ) -> None:
        self.session = session
        self.eligibility_filter = eligibility_filter or EligibilityFilter()
        self.scorer = scorer or WeightedScorer()
        self.similarity_engine = similarity_engine or PlayerSimilarityEngine(self.eligibility_filter)

    def _load_candidates(self, season: str) -> list[CandidateRecord]:
        stmt = (
            select(Player, PlayerSeasonStat, PlayerEngineeredFeature, DataSource)
            .join(PlayerSeasonStat, Player.player_id == PlayerSeasonStat.player_id)
            .join(
                PlayerEngineeredFeature,
                (Player.player_id == PlayerEngineeredFeature.player_id)
                & (PlayerSeasonStat.season == PlayerEngineeredFeature.season),
            )
            .outerjoin(DataSource, PlayerSeasonStat.source_id == DataSource.source_id)
            .where(PlayerSeasonStat.season == season)
        )

        rows = self.session.execute(stmt).all()
        candidates: list[CandidateRecord] = []

        for player, stat, feat, source in rows:
            profile = PlayerProfile(
                player_id=player.player_id,
                full_name=player.full_name,
                age=player.age,
                nationality=player.nationality,
                current_club=player.current_club,
                league=player.league,
                primary_position=player.primary_position,
                detailed_position=player.detailed_position,
                preferred_foot=player.preferred_foot,
                market_value_eur=player.market_value_eur,
                contract_expires=player.contract_expires,
            )

            pct_dict = {
                col: round(getattr(feat, col), 2)
                for col in PERCENTILE_COLUMNS
                if getattr(feat, col) is not None
            }

            metrics = PlayerMetricsSnapshot(
                season=stat.season,
                minutes_played=stat.minutes_played,
                is_low_sample=feat.is_low_sample,
                goals_p90=feat.goals_p90,
                assists_p90=feat.assists_p90,
                xg_p90=feat.xg_p90,
                xag_p90=feat.xag_p90,
                prg_passes_p90=feat.prg_passes_p90,
                prg_carries_p90=feat.prg_carries_p90,
                key_passes_p90=feat.key_passes_p90,
                tackles_int_p90=feat.tackles_int_p90,
                recoveries_p90=feat.recoveries_p90,
                percentiles=pct_dict,
            )

            provenance = []
            if source is not None:
                provenance.append(
                    DataProvenance(
                        source_name=source.name,
                        source_type=source.source_type,
                        last_updated_at=source.last_updated_at,
                    )
                )

            candidates.append(
                CandidateRecord(player=profile, metrics=metrics, provenance=provenance)
            )

        return candidates

    def search_players(
        self, request: ScoutingRequest
    ) -> tuple[list[RankedPlayer], EligibilityDiagnostics]:
        """Esegue filtro di idoneità + ranking pesato e restituisce classifica e diagnostica."""
        all_candidates = self._load_candidates(season=request.season)
        eligible, diagnostics = self.eligibility_filter.filter(
            all_candidates, request.hard_constraints
        )
        ranked = self.scorer.score_and_rank(
            eligible, request.soft_preferences, top_k=request.top_k
        )
        return ranked, diagnostics

    def get_available_filters(self, season: str = "2026-2027") -> dict[str, list[str]]:
        """Restituisce campionati, nazionalità e sottoruoli presenti nel DB (utile per la UI)."""
        candidates = self._load_candidates(season=season)
        leagues = sorted({c.player.league for c in candidates if c.player.league})
        nationalities = sorted({c.player.nationality for c in candidates if c.player.nationality})
        detailed_positions = sorted(
            {c.player.detailed_position for c in candidates if c.player.detailed_position}
        )
        return {
            "leagues": leagues,
            "nationalities": nationalities,
            "detailed_positions": detailed_positions,
        }

    def list_candidates(self, season: str = "2026-2027") -> list[CandidateRecord]:
        """Return all players with engineered features for a season, sorted by name."""
        candidates = self._load_candidates(season=season)
        candidates.sort(key=lambda c: c.player.full_name.lower())
        return candidates

    def find_similar_players(
        self,
        target_player_id: int,
        season: str = "2026-2027",
        top_k: int = 10,
        same_position_group: bool = True,
        same_detailed_position: bool = False,
        constraints: HardConstraints | None = None,
    ) -> tuple[CandidateRecord, list[SimilarPlayer], EligibilityDiagnostics]:
        """Find the top-K statistically similar players to a target player."""
        all_candidates = self._load_candidates(season=season)
        return self.similarity_engine.find_similar(
            target_player_id=target_player_id,
            all_candidates=all_candidates,
            top_k=top_k,
            same_position_group=same_position_group,
            same_detailed_position=same_detailed_position,
            constraints=constraints,
        )