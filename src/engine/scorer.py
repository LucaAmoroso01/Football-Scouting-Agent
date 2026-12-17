from pathlib import Path

import yaml

from configs.settings import settings
from src.engine.eligibility import CandidateRecord
from src.schemas.player import RankedPlayer
from src.schemas.scouting_request import SoftPreferences


class WeightedScorer:
    """Calcola il compatibility_score (0-100) usando pesi configurabili per ruolo."""

    def __init__(
        self,
        weights_path: Path | None = None,
        styles_path: Path | None = None,
        boost_factor: float | None = None,
    ) -> None:
        self.weights_path = weights_path or (settings.configs_dir / "position_weights.yaml")
        self.styles_path = styles_path or (settings.configs_dir / "playing_styles.yaml")
        self.boost_factor = boost_factor if boost_factor is not None else settings.attribute_boost_factor

        with open(self.weights_path, encoding="utf-8") as f:
            self.position_weights: dict[str, dict[str, float]] = yaml.safe_load(f)

        with open(self.styles_path, encoding="utf-8") as f:
            styles_cfg = yaml.safe_load(f)
            self.attribute_to_feature: dict[str, str] = styles_cfg.get("attribute_to_feature", {})
            self.playing_styles: dict[str, dict] = styles_cfg.get("playing_styles", {})

    def _resolve_weights(self, position_group: str, preferences: SoftPreferences) -> dict[str, float]:
        """Determina e normalizza a 1.0 i pesi finali per un dato ruolo e preferenze."""
        if preferences.custom_weights:
            weights = {k: float(v) for k, v in preferences.custom_weights.items() if v > 0}
        else:
            base = self.position_weights.get(position_group, self.position_weights["MF"])
            weights = dict(base)

            # 1. Boost dagli attributi preferiti
            for attr in preferences.preferred_attributes:
                feature = self.attribute_to_feature.get(attr.strip().lower())
                if feature:
                    weights[feature] = weights.get(feature, 0.10) * (1.0 + self.boost_factor)

            # 2. Boost dallo stile di gioco preferito
            if preferences.preferred_playing_style:
                style_key = preferences.preferred_playing_style.strip().lower()
                style_def = self.playing_styles.get(style_key)
                if style_def:
                    for feature in style_def.get("boost_features", []):
                        weights[feature] = weights.get(feature, 0.10) * (1.0 + self.boost_factor)

        total = sum(weights.values())
        if total <= 0:
            raise ValueError(f"Invalid weights for position group {position_group}")
        return {k: v / total for k, v in weights.items()}

    def score_and_rank(
        self,
        candidates: list[CandidateRecord],
        preferences: SoftPreferences,
        top_k: int = 10,
    ) -> list[RankedPlayer]:
        scored: list[RankedPlayer] = []

        for cand in candidates:
            target_weights = self._resolve_weights(cand.player.primary_position, preferences)
            percentiles = cand.metrics.percentiles
            warnings: list[str] = []

            if cand.metrics.is_low_sample:
                warnings.append(
                    f"Low sample size: only {cand.metrics.minutes_played} minutes played."
                )

            if cand.player.market_value_eur is None:
                warnings.append("Market value unavailable in dataset.")

            # Filter only dimensions actually populated for this player
            available_weights: dict[str, float] = {}
            for feat, w in target_weights.items():
                val = percentiles.get(feat)
                if val is not None:
                    available_weights[feat] = w
                else:
                    feat_label = feat.removeprefix("pct_").replace("_", " ").title()
                    warnings.append(f"Missing metric excluded from scoring: {feat_label}.")

            if not available_weights:
                continue

            # Rinormalizza i pesi disponibili affinché la somma resti 1.0 (scala 0-100)
            avail_sum = sum(available_weights.values())
            norm_weights = {k: v / avail_sum for k, v in available_weights.items()}

            breakdown: dict[str, float] = {}
            total_score = 0.0
            for feat, w in norm_weights.items():
                contribution = round(percentiles[feat] * w, 2)
                breakdown[feat] = contribution
                total_score += percentiles[feat] * w

            # Lieve penalità/segnalazione trasparente sul piede preferito, senza alterare i percentili
            if (
                preferences.preferred_foot
                and preferences.preferred_foot != "Both"
                and cand.player.preferred_foot
                and cand.player.preferred_foot.lower() != preferences.preferred_foot.lower()
            ):
                warnings.append(
                    f"Preferred foot differs from request ({cand.player.preferred_foot})."
                )

            final_score = round(min(max(total_score, 0.0), 100.0), 2)

            scored.append(
                RankedPlayer(
                    rank=0,  # Assegnato dopo l'ordinamento
                    player=cand.player,
                    metrics=cand.metrics,
                    compatibility_score=final_score,
                    score_breakdown=breakdown,
                    warnings=warnings,
                    provenance=cand.provenance,
                )
            )

        # Ordina per punteggio decrescente, a parità di punteggio per minuti giocati decrescenti
        scored.sort(key=lambda r: (r.compatibility_score, r.metrics.minutes_played), reverse=True)

        ranked = scored[:top_k]
        for idx, item in enumerate(ranked, start=1):
            item.rank = idx

        return ranked