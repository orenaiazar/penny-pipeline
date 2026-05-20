"""Persist scoring results to the database."""

from __future__ import annotations

import logging
from decimal import Decimal

from sqlalchemy.orm import Session

from penny_pipeline.db.models import Score
from penny_pipeline.scoring.engine import ScoringResult

logger = logging.getLogger(__name__)


def store_score(session: Session, result: ScoringResult) -> Score:
    """Insert a new Score row from a ScoringResult. Scores are append-only."""
    row = Score(
        ticker=result.ticker,
        scored_at=result.scored_at,
        fundamental_score=Decimal(str(result.fundamental_score)),
        technical_score=Decimal(str(result.technical_score)),
        catalyst_score=Decimal(str(result.catalyst_score)),
        risk_score=Decimal(str(result.risk_score)),
        composite_score=Decimal(str(result.composite_score)),
        confidence_tier=result.confidence_tier,
    )
    session.add(row)
    session.flush()
    logger.info("Stored score for %s: composite=%.1f tier=%s (id=%d)",
                result.ticker, result.composite_score,
                result.confidence_tier.value, row.id)
    return row
