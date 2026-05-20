"""Composite scoring and tier assignment.

Combines the four pillar scores with configurable weights into a single
0-100 composite score and assigns a confidence tier (A/B/C/D).
"""

from __future__ import annotations

from dataclasses import dataclass

from penny_pipeline.db.models import ConfidenceTier


@dataclass
class ScoringWeights:
    fundamental: float = 0.30
    technical: float = 0.25
    catalyst: float = 0.25
    risk: float = 0.20

    def validate(self) -> None:
        total = self.fundamental + self.technical + self.catalyst + self.risk
        if abs(total - 1.0) > 0.01:
            raise ValueError(f"Scoring weights must sum to 1.0, got {total:.4f}")
        for name, val in [
            ("fundamental", self.fundamental),
            ("technical", self.technical),
            ("catalyst", self.catalyst),
            ("risk", self.risk),
        ]:
            if val < 0 or val > 1:
                raise ValueError(f"Weight '{name}' must be between 0 and 1, got {val}")


TIER_THRESHOLDS = [
    (75, ConfidenceTier.A),
    (55, ConfidenceTier.B),
    (35, ConfidenceTier.C),
]
DEFAULT_TIER = ConfidenceTier.D


def assign_tier(composite_score: float) -> ConfidenceTier:
    for threshold, tier in TIER_THRESHOLDS:
        if composite_score >= threshold:
            return tier
    return DEFAULT_TIER


def compute_composite(
    fundamental: float,
    technical: float,
    catalyst: float,
    risk: float,
    weights: ScoringWeights | None = None,
) -> tuple[float, ConfidenceTier]:
    """Compute weighted composite score and assign tier.

    All pillar scores should be 0-100.
    Risk score is already inverted (100 = low risk = good).
    """
    if weights is None:
        weights = ScoringWeights()
    weights.validate()

    composite = (
        fundamental * weights.fundamental
        + technical * weights.technical
        + catalyst * weights.catalyst
        + risk * weights.risk
    )
    composite = round(min(100.0, max(0.0, composite)), 2)
    tier = assign_tier(composite)
    return composite, tier
