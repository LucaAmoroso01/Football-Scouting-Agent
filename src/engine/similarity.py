from __future__ import annotations

import math

import numpy as np

from src.engine.eligibility import CandidateRecord, EligibilityFilter
from src.schemas.player import EligibilityDiagnostics, SimilarPlayer
from src.schemas.scouting_request import HardConstraints

PER90_FEATURES: tuple[str, ...] = (
    "goals_p90",
    "assists_p90",
    "xg_p90",
    "xag_p90",
    "prg_passes_p90",
    "prg_carries_p90",
    "key_passes_p90",
    "tackles_int_p90",
    "recoveries_p90",
)

PERCENTILE_FEATURES: tuple[str, ...] = (
    "pct_passing",
    "pct_progression",
    "pct_defensive",
    "pct_attacking",
    "pct_ball_retention",
    "pct_goalkeeping",
)


def _extract_feature_map(cand: CandidateRecord) -> dict[str, float]:
    """Extract all non-null numeric performance features for a candidate (never imputing 0)."""
    feats: dict[str, float] = {}
    for pct_key in PERCENTILE_FEATURES:
        val = cand.metrics.percentiles.get(pct_key)
        if val is not None and not math.isnan(val):
            feats[pct_key] = float(val)
    for p90_key in PER90_FEATURES:
        val = getattr(cand.metrics, p90_key, None)
        if val is not None and not math.isnan(val):
            feats[p90_key] = float(val)
    return feats


class PlayerSimilarityEngine:
    """Deterministic vector-similarity engine to find statistical replacements for a target player.

    Computes cohort-standardized feature vectors using only populated metrics (no zero-imputation)
    and blends cosine profile similarity with standardized Euclidean proximity on a 0–100 scale.
    """

    def __init__(self, eligibility_filter: EligibilityFilter | None = None) -> None:
        self.eligibility_filter = eligibility_filter or EligibilityFilter()

    def find_similar(
        self,
        target_player_id: int,
        all_candidates: list[CandidateRecord],
        top_k: int = 10,
        same_position_group: bool = True,
        same_detailed_position: bool = False,
        constraints: HardConstraints | None = None,
    ) -> tuple[CandidateRecord, list[SimilarPlayer], EligibilityDiagnostics]:
        target = next(
            (c for c in all_candidates if c.player.player_id == target_player_id),
            None,
        )
        if target is None:
            raise ValueError(f"Target player_id={target_player_id} not found in candidate pool.")

        target_feats = _extract_feature_map(target)
        if len(target_feats) < 2:
            raise ValueError(
                f"Target player '{target.player.full_name}' has fewer than 2 populated metrics for similarity."
            )

        # Cohort used for feature standardization (same position group by default)
        cohort = (
            [c for c in all_candidates if c.player.primary_position == target.player.primary_position]
            if same_position_group
            else list(all_candidates)
        )

        # Compute mean & std per feature across the cohort using only non-null values
        feature_stats: dict[str, tuple[float, float]] = {}
        cohort_feat_maps = {c.player.player_id: _extract_feature_map(c) for c in cohort}
        for feat_name in target_feats:
            vals = [fm[feat_name] for fm in cohort_feat_maps.values() if feat_name in fm]
            if len(vals) >= 2:
                arr = np.array(vals, dtype=float)
                mean = float(np.mean(arr))
                std = float(np.std(arr))
                feature_stats[feat_name] = (mean, std if std > 1e-9 else 1.0)
            else:
                feature_stats[feat_name] = (target_feats[feat_name], 1.0)

        # Candidate pool excluding the target player itself
        pool = [c for c in cohort if c.player.player_id != target_player_id]

        if constraints is not None:
            eff_constraints = constraints.model_copy(deep=True)
            if same_position_group and eff_constraints.position_group is None:
                eff_constraints.position_group = target.player.primary_position  # type: ignore[assignment]
            if same_detailed_position and target.player.detailed_position and eff_constraints.detailed_position is None:
                eff_constraints.detailed_position = target.player.detailed_position
            eligible, diagnostics = self.eligibility_filter.filter(pool, eff_constraints)
        elif same_detailed_position and target.player.detailed_position:
            eff_constraints = HardConstraints(
                position_group=target.player.primary_position if same_position_group else None,  # type: ignore[arg-type]
                detailed_position=target.player.detailed_position,
                min_minutes=0,
            )
            eligible, diagnostics = self.eligibility_filter.filter(pool, eff_constraints)
        else:
            eligible = pool
            diagnostics = EligibilityDiagnostics(
                total_candidates=len(pool),
                eligible_count=len(pool),
                dropped_by_constraint={},
            )

        scored: list[SimilarPlayer] = []
        for cand in eligible:
            cand_feats = cohort_feat_maps.get(cand.player.player_id) or _extract_feature_map(cand)
            shared = [f for f in target_feats if f in cand_feats]
            if len(shared) < 2:
                continue

            v_target = np.array(
                [(target_feats[f] - feature_stats[f][0]) / feature_stats[f][1] for f in shared],
                dtype=float,
            )
            v_cand = np.array(
                [(cand_feats[f] - feature_stats[f][0]) / feature_stats[f][1] for f in shared],
                dtype=float,
            )

            # Cosine similarity mapped [-1, 1] -> [0, 1]
            norm_t = float(np.linalg.norm(v_target))
            norm_c = float(np.linalg.norm(v_cand))
            if norm_t > 1e-9 and norm_c > 1e-9:
                cos_sim = float(np.dot(v_target, v_cand) / (norm_t * norm_c))
                cos_01 = (max(min(cos_sim, 1.0), -1.0) + 1.0) / 2.0
            else:
                cos_01 = 1.0 if np.allclose(v_target, v_cand, atol=1e-6) else 0.5

            # Root-mean-square standardized distance mapped [0, inf) -> (0, 1]
            rms_dist = float(np.sqrt(np.mean((v_target - v_cand) ** 2)))
            prox_01 = 1.0 / (1.0 + rms_dist)

            sim_score = round(min(max(100.0 * (0.45 * cos_01 + 0.55 * prox_01), 0.0), 100.0), 2)

            pct_deltas = {
                k: round(cand.metrics.percentiles[k] - target.metrics.percentiles[k], 1)
                for k in target.metrics.percentiles
                if k in cand.metrics.percentiles
            }

            warnings: list[str] = []
            if cand.metrics.is_low_sample:
                warnings.append(f"Low sample size: only {cand.metrics.minutes_played} minutes played.")
            if cand.player.market_value_eur is None:
                warnings.append("Market value unavailable in dataset.")
            if len(shared) < len(target_feats):
                warnings.append(
                    f"Partial feature overlap: compared on {len(shared)} of {len(target_feats)} available metrics."
                )

            scored.append(
                SimilarPlayer(
                    rank=0,
                    player=cand.player,
                    metrics=cand.metrics,
                    similarity_score=sim_score,
                    shared_features_count=len(shared),
                    percentile_deltas=pct_deltas,
                    warnings=warnings,
                    provenance=cand.provenance,
                )
            )

        scored.sort(key=lambda s: (s.similarity_score, s.metrics.minutes_played), reverse=True)
        top_results = scored[:top_k]
        for idx, item in enumerate(top_results, start=1):
            item.rank = idx

        return target, top_results, diagnostics
