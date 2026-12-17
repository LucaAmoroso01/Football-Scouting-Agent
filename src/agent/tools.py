from __future__ import annotations

import json

from src.engine.eligibility import CandidateRecord
from src.processing.cleaner import normalize_name
from src.schemas.player import EligibilityDiagnostics, RankedPlayer, SimilarPlayer
from src.schemas.scouting_request import HardConstraints, ScoutingRequest
from src.services.scouting_service import ScoutingService

CONSTRAINT_RELAXATION_HINTS: dict[str, str] = {
    "max_transfer_budget_eur": "Increase the maximum transfer budget cap",
    "missing_market_value": "Enable 'include players with unknown market value'",
    "min_minutes": "Lower the minimum minutes played threshold",
    "max_age": "Increase the maximum age limit",
    "min_age": "Lower the minimum age limit",
    "detailed_position": "Broaden from a specific sub-role to the full position group",
    "leagues": "Expand the league filter to include more competitions",
    "nationalities": "Remove or broaden the nationality filter",
    "contract_expires": "Extend or remove the contract expiry year filter",
    "position_group": "Verify the requested position group",
}


class ScoutingTools:
    """Deterministic tool facade exposed to the Single Orchestrator Agent.

    All filtering, per-90' calculations, cohort percentiles, and ranking stay
    inside ScoutingService (Python/Pandas) — never delegated to the LLM.
    """

    def __init__(self, service: ScoutingService) -> None:
        self.service = service

    def get_available_filters(self, season: str) -> dict[str, list[str]]:
        return self.service.get_available_filters(season=season)

    def search_players(
        self, request: ScoutingRequest
    ) -> tuple[list[RankedPlayer], EligibilityDiagnostics]:
        return self.service.search_players(request)

    def resolve_player_by_name(self, query_name: str, season: str) -> CandidateRecord | None:
        """Resolve a natural-language player name (e.g. 'Anguissa', 'Zielinski') to a DB candidate."""
        norm_query = normalize_name(query_name)
        if not norm_query:
            return None
        candidates = self.service.list_candidates(season=season)
        # 1. Exact normalized match
        exact = [c for c in candidates if normalize_name(c.player.full_name) == norm_query]
        if exact:
            return max(exact, key=lambda c: c.metrics.minutes_played)
        # 2. Token / substring match (e.g. surname 'anguissa' -> 'frank anguissa')
        partial = [c for c in candidates if norm_query in normalize_name(c.player.full_name)]
        if partial:
            return max(partial, key=lambda c: c.metrics.minutes_played)
        return None

    def find_similar_players(
        self,
        target_player_id: int,
        season: str,
        top_k: int = 10,
        constraints: HardConstraints | None = None,
    ) -> tuple[CandidateRecord, list[SimilarPlayer], EligibilityDiagnostics]:
        return self.service.find_similar_players(
            target_player_id=target_player_id,
            season=season,
            top_k=top_k,
            same_position_group=True,
            constraints=constraints,
        )

    @staticmethod
    def serialize_similar_for_llm(
        target: CandidateRecord,
        similar: list[SimilarPlayer],
        diagnostics: EligibilityDiagnostics,
        request: ScoutingRequest,
    ) -> str:
        """Serialize verified deterministic similarity results for grounded LLM synthesis."""
        payload = {
            "season": request.season,
            "mode": "similar_player_replacement",
            "target_player": {
                "full_name": target.player.full_name,
                "age": target.player.age,
                "club": target.player.current_club,
                "league": target.player.league,
                "primary_position": target.player.primary_position,
                "detailed_position": target.player.detailed_position,
                "market_value_eur": target.player.market_value_eur,
                "minutes_played": target.metrics.minutes_played,
                "percentiles": target.metrics.percentiles,
            },
            "constraints": request.hard_constraints.model_dump(exclude_none=True),
            "diagnostics": diagnostics.model_dump(),
            "similar_players": [
                {
                    "rank": s.rank,
                    "full_name": s.player.full_name,
                    "age": s.player.age,
                    "club": s.player.current_club,
                    "league": s.player.league,
                    "detailed_position": s.player.detailed_position or s.player.primary_position,
                    "preferred_foot": s.player.preferred_foot,
                    "market_value_eur": s.player.market_value_eur,
                    "contract_expires": s.player.contract_expires,
                    "minutes_played": s.metrics.minutes_played,
                    "similarity_score": s.similarity_score,
                    "shared_features_count": s.shared_features_count,
                    "percentile_deltas": s.percentile_deltas,
                    "percentiles": s.metrics.percentiles,
                    "warnings": s.warnings,
                    "provenance": [
                        {
                            "source_name": p.source_name,
                            "last_updated_at": p.last_updated_at.strftime("%Y-%m-%d"),
                        }
                        for p in s.provenance
                    ],
                }
                for s in similar
            ],
        }
        return json.dumps(payload, indent=2)

    @staticmethod
    def suggest_relaxations(
        diagnostics: EligibilityDiagnostics,
    ) -> list[str]:
        """Build deterministic, impact-ordered constraint relaxation suggestions."""
        if not diagnostics.dropped_by_constraint:
            return ["No candidates found for the selected season in the database."]

        ordered = sorted(
            diagnostics.dropped_by_constraint.items(),
            key=lambda kv: kv[1],
            reverse=True,
        )
        suggestions: list[str] = []
        for constraint_key, dropped_count in ordered[:4]:
            # Skip position_group if other more specific constraints are causing exclusions
            if constraint_key == "position_group" and len(ordered) > 1:
                continue
            hint = CONSTRAINT_RELAXATION_HINTS.get(
                constraint_key, f"Relax constraint '{constraint_key}'"
            )
            suggestions.append(f"{hint} (excluded {dropped_count:,} candidates).")

        if not suggestions:
            top_key, top_count = ordered[0]
            hint = CONSTRAINT_RELAXATION_HINTS.get(top_key, f"Relax '{top_key}'")
            suggestions.append(f"{hint} (excluded {top_count:,} candidates).")
        return suggestions

    @staticmethod
    def serialize_shortlist_for_llm(
        ranked: list[RankedPlayer],
        diagnostics: EligibilityDiagnostics,
        request: ScoutingRequest,
    ) -> str:
        """Serialize strictly verified deterministic data for grounded LLM synthesis."""
        payload = {
            "season": request.season,
            "constraints": request.hard_constraints.model_dump(exclude_none=True),
            "preferences": request.soft_preferences.model_dump(exclude_none=True),
            "diagnostics": diagnostics.model_dump(),
            "shortlist": [
                {
                    "rank": r.rank,
                    "full_name": r.player.full_name,
                    "age": r.player.age,
                    "nationality": r.player.nationality,
                    "club": r.player.current_club,
                    "league": r.player.league,
                    "primary_position": r.player.primary_position,
                    "detailed_position": r.player.detailed_position,
                    "preferred_foot": r.player.preferred_foot,
                    "market_value_eur": r.player.market_value_eur,
                    "minutes_played": r.metrics.minutes_played,
                    "is_low_sample": r.metrics.is_low_sample,
                    "compatibility_score": r.compatibility_score,
                    "score_breakdown": r.score_breakdown,
                    "percentiles": r.metrics.percentiles,
                    "per90": {
                        "goals_p90": round(r.metrics.goals_p90, 2) if r.metrics.goals_p90 is not None else None,
                        "assists_p90": round(r.metrics.assists_p90, 2) if r.metrics.assists_p90 is not None else None,
                        "xg_p90": round(r.metrics.xg_p90, 2) if r.metrics.xg_p90 is not None else None,
                        "xag_p90": round(r.metrics.xag_p90, 2) if r.metrics.xag_p90 is not None else None,
                        "prg_passes_p90": round(r.metrics.prg_passes_p90, 2) if r.metrics.prg_passes_p90 is not None else None,
                        "prg_carries_p90": round(r.metrics.prg_carries_p90, 2) if r.metrics.prg_carries_p90 is not None else None,
                        "key_passes_p90": round(r.metrics.key_passes_p90, 2) if r.metrics.key_passes_p90 is not None else None,
                        "tackles_int_p90": round(r.metrics.tackles_int_p90, 2) if r.metrics.tackles_int_p90 is not None else None,
                        "recoveries_p90": round(r.metrics.recoveries_p90, 2) if r.metrics.recoveries_p90 is not None else None,
                    },
                    "warnings": r.warnings,
                    "provenance": [
                        {
                            "source_name": p.source_name,
                            "last_updated_at": p.last_updated_at.strftime("%Y-%m-%d"),
                        }
                        for p in r.provenance
                    ],
                }
                for r in ranked
            ],
        }
        return json.dumps(payload, indent=2)
