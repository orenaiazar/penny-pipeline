"""Scoring engine — orchestrates all pillars for a given ticker."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from penny_pipeline.db.models import ConfidenceTier
from penny_pipeline.scoring.catalyst import CatalystBreakdown, CatalystData, score_catalyst
from penny_pipeline.scoring.composite import ScoringWeights, compute_composite
from penny_pipeline.scoring.fundamental import FundamentalBreakdown, FundamentalData, score_fundamental
from penny_pipeline.scoring.risk import RiskBreakdown, RiskData, score_risk
from penny_pipeline.scoring.technical import TechnicalBreakdown, score_technical

import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class ScoringResult:
    ticker: str
    scored_at: datetime
    fundamental_score: float
    technical_score: float
    catalyst_score: float
    risk_score: float
    composite_score: float
    confidence_tier: ConfidenceTier
    fundamental_breakdown: FundamentalBreakdown
    technical_breakdown: TechnicalBreakdown
    catalyst_breakdown: CatalystBreakdown
    risk_breakdown: RiskBreakdown


def score_ticker(
    ticker: str,
    fundamental_data: FundamentalData,
    closes: np.ndarray,
    volumes: np.ndarray,
    catalyst_data: CatalystData,
    risk_data: RiskData,
    weights: ScoringWeights | None = None,
    scored_at: datetime | None = None,
) -> ScoringResult:
    """Run the full 4-pillar scoring pipeline for a ticker.

    This is the main entry point. Each pillar is scored independently,
    then combined into a composite score with tier assignment.
    Idempotent — same inputs always produce the same output.
    """
    if scored_at is None:
        scored_at = datetime.now(timezone.utc)

    fundamental_score, fundamental_bd = score_fundamental(fundamental_data)
    technical_score, technical_bd = score_technical(closes, volumes)
    catalyst_score, catalyst_bd = score_catalyst(catalyst_data)
    risk_score, risk_bd = score_risk(risk_data)

    composite, tier = compute_composite(
        fundamental=fundamental_score,
        technical=technical_score,
        catalyst=catalyst_score,
        risk=risk_score,
        weights=weights,
    )

    logger.info(
        "%s scored: F=%.1f T=%.1f C=%.1f R=%.1f → composite=%.1f tier=%s",
        ticker,
        fundamental_score,
        technical_score,
        catalyst_score,
        risk_score,
        composite,
        tier.value,
    )

    return ScoringResult(
        ticker=ticker,
        scored_at=scored_at,
        fundamental_score=fundamental_score,
        technical_score=technical_score,
        catalyst_score=catalyst_score,
        risk_score=risk_score,
        composite_score=composite,
        confidence_tier=tier,
        fundamental_breakdown=fundamental_bd,
        technical_breakdown=technical_bd,
        catalyst_breakdown=catalyst_bd,
        risk_breakdown=risk_bd,
    )
