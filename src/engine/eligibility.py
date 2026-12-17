from dataclasses import dataclass

from src.schemas.player import (
    DataProvenance,
    EligibilityDiagnostics,
    PlayerMetricsSnapshot,
    PlayerProfile,
)
from src.schemas.scouting_request import HardConstraints


@dataclass
class CandidateRecord:
    """Struttura interna che aggrega profilo, metriche e provenienza prima del ranking."""
    player: PlayerProfile
    metrics: PlayerMetricsSnapshot
    provenance: list[DataProvenance]


class EligibilityFilter:
    """Applica i vincoli rigidi (HardConstraints) e produce la diagnostica degli scarti."""

    def filter(
        self,
        candidates: list[CandidateRecord],
        constraints: HardConstraints,
    ) -> tuple[list[CandidateRecord], EligibilityDiagnostics]:
        dropped: dict[str, int] = {
            "position_group": 0,
            "detailed_position": 0,
            "min_age": 0,
            "max_age": 0,
            "max_transfer_budget_eur": 0,
            "missing_market_value": 0,
            "min_minutes": 0,
            "leagues": 0,
            "nationalities": 0,
            "contract_expires": 0,
        }

        leagues_norm = {lg.strip().lower() for lg in constraints.leagues}
        nationalities_norm = {nat.strip().lower() for nat in constraints.nationalities}
        detailed_norm = constraints.detailed_position.strip().upper() if constraints.detailed_position else None

        eligible: list[CandidateRecord] = []

        for cand in candidates:
            p = cand.player
            m = cand.metrics

            if constraints.position_group and p.primary_position != constraints.position_group:
                dropped["position_group"] += 1
                continue

            if detailed_norm and (not p.detailed_position or p.detailed_position.upper() != detailed_norm):
                dropped["detailed_position"] += 1
                continue

            if m.minutes_played < constraints.min_minutes:
                dropped["min_minutes"] += 1
                continue

            if constraints.min_age is not None and (p.age is None or p.age < constraints.min_age):
                dropped["min_age"] += 1
                continue

            if constraints.max_age is not None and (p.age is None or p.age > constraints.max_age):
                dropped["max_age"] += 1
                continue

            if constraints.max_transfer_budget_eur is not None:
                if p.market_value_eur is None:
                    if not constraints.include_missing_market_value:
                        dropped["missing_market_value"] += 1
                        continue
                elif p.market_value_eur > constraints.max_transfer_budget_eur:
                    dropped["max_transfer_budget_eur"] += 1
                    continue

            if leagues_norm and (not p.league or p.league.strip().lower() not in leagues_norm):
                dropped["leagues"] += 1
                continue

            if nationalities_norm and (not p.nationality or p.nationality.strip().lower() not in nationalities_norm):
                dropped["nationalities"] += 1
                continue

            if constraints.contract_expires_before_year is not None:
                if not p.contract_expires:
                    dropped["contract_expires"] += 1
                    continue
                try:
                    exp_year = int(str(p.contract_expires).strip()[:4])
                except ValueError:
                    dropped["contract_expires"] += 1
                    continue
                if exp_year > constraints.contract_expires_before_year:
                    dropped["contract_expires"] += 1
                    continue

            eligible.append(cand)

        diagnostics = EligibilityDiagnostics(
            total_candidates=len(candidates),
            eligible_count=len(eligible),
            dropped_by_constraint={k: v for k, v in dropped.items() if v > 0},
        )
        return eligible, diagnostics