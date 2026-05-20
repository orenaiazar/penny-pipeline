"""Database queries for dashboard views."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from penny_pipeline.db.models import (
    Alert,
    ConfidenceTier,
    Position,
    RedFlag,
    Score,
    Stock,
    UniverseStatus,
)


def get_latest_scores(session: Session, limit: int = 50) -> pd.DataFrame:
    """Get the most recent score per ticker, ranked by composite score."""
    latest_sub = (
        select(Score.ticker, func.max(Score.scored_at).label("max_scored_at"))
        .group_by(Score.ticker)
        .subquery()
    )
    stmt = (
        select(Score)
        .join(
            latest_sub,
            (Score.ticker == latest_sub.c.ticker)
            & (Score.scored_at == latest_sub.c.max_scored_at),
        )
        .order_by(Score.composite_score.desc())
        .limit(limit)
    )
    rows = session.execute(stmt).scalars().all()
    if not rows:
        return pd.DataFrame(
            columns=[
                "ticker",
                "composite_score",
                "confidence_tier",
                "fundamental_score",
                "technical_score",
                "catalyst_score",
                "risk_score",
                "scored_at",
            ]
        )
    return pd.DataFrame(
        [
            {
                "ticker": s.ticker,
                "composite_score": float(s.composite_score or 0),
                "confidence_tier": s.confidence_tier.value if s.confidence_tier else "?",
                "fundamental_score": float(s.fundamental_score or 0),
                "technical_score": float(s.technical_score or 0),
                "catalyst_score": float(s.catalyst_score or 0),
                "risk_score": float(s.risk_score or 0),
                "scored_at": s.scored_at,
            }
            for s in rows
        ]
    )


def get_tier_ab_entries(session: Session, since_hours: int = 24) -> pd.DataFrame:
    """Get Tier A/B scored entries within the last N hours."""
    cutoff = datetime.now(UTC) - timedelta(hours=since_hours)
    stmt = (
        select(Score)
        .where(
            Score.scored_at >= cutoff,
            Score.confidence_tier.in_([ConfidenceTier.A, ConfidenceTier.B]),
        )
        .order_by(Score.composite_score.desc())
    )
    rows = session.execute(stmt).scalars().all()
    if not rows:
        return pd.DataFrame(
            columns=[
                "ticker",
                "composite_score",
                "confidence_tier",
                "fundamental_score",
                "technical_score",
                "catalyst_score",
                "risk_score",
                "scored_at",
            ]
        )
    return pd.DataFrame(
        [
            {
                "ticker": s.ticker,
                "composite_score": float(s.composite_score or 0),
                "confidence_tier": s.confidence_tier.value if s.confidence_tier else "?",
                "fundamental_score": float(s.fundamental_score or 0),
                "technical_score": float(s.technical_score or 0),
                "catalyst_score": float(s.catalyst_score or 0),
                "risk_score": float(s.risk_score or 0),
                "scored_at": s.scored_at,
            }
            for s in rows
        ]
    )


def get_recent_alerts(session: Session, limit: int = 20) -> pd.DataFrame:
    """Get recent alerts ordered by recency."""
    stmt = select(Alert).order_by(Alert.created_at.desc()).limit(limit)
    rows = session.execute(stmt).scalars().all()
    if not rows:
        return pd.DataFrame(
            columns=["alert_type", "severity", "ticker", "message", "acknowledged", "created_at"]
        )
    return pd.DataFrame(
        [
            {
                "alert_type": a.alert_type,
                "severity": a.severity.value,
                "ticker": a.ticker or "",
                "message": a.message,
                "acknowledged": a.acknowledged,
                "created_at": a.created_at,
            }
            for a in rows
        ]
    )


def get_open_positions(session: Session) -> pd.DataFrame:
    """Get all open positions with P&L."""
    stmt = select(Position).where(Position.status == "open").order_by(Position.ticker)
    rows = session.execute(stmt).scalars().all()
    if not rows:
        return pd.DataFrame(
            columns=[
                "ticker",
                "quantity",
                "avg_entry_price",
                "current_price",
                "unrealized_pnl",
                "market_value",
                "cost_basis",
                "pnl_pct",
                "opened_at",
            ]
        )
    data = []
    for p in rows:
        entry = float(p.avg_entry_price or 0)
        current = float(p.current_price or 0)
        qty = p.quantity
        cost_basis = entry * qty
        market_value = current * qty
        pnl = float(p.unrealized_pnl or (market_value - cost_basis))
        pnl_pct = (pnl / cost_basis * 100) if cost_basis > 0 else 0.0
        data.append(
            {
                "ticker": p.ticker,
                "quantity": qty,
                "avg_entry_price": entry,
                "current_price": current,
                "unrealized_pnl": pnl,
                "market_value": market_value,
                "cost_basis": cost_basis,
                "pnl_pct": pnl_pct,
                "opened_at": p.opened_at,
            }
        )
    return pd.DataFrame(data)


def get_universe_summary(session: Session) -> dict[str, int]:
    """Count stocks by status."""
    result: dict[str, int] = {}
    for status in UniverseStatus:
        count = (
            session.execute(
                select(func.count(Stock.id)).where(Stock.status == status)
            ).scalar()
            or 0
        )
        result[status.value] = count
    result["total"] = sum(result.values())
    return result


def get_score_history(session: Session, ticker: str, limit: int = 30) -> pd.DataFrame:
    """Get score history for a single ticker."""
    stmt = (
        select(Score)
        .where(Score.ticker == ticker)
        .order_by(Score.scored_at.desc())
        .limit(limit)
    )
    rows = session.execute(stmt).scalars().all()
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(
        [
            {
                "scored_at": s.scored_at,
                "composite_score": float(s.composite_score or 0),
                "fundamental_score": float(s.fundamental_score or 0),
                "technical_score": float(s.technical_score or 0),
                "catalyst_score": float(s.catalyst_score or 0),
                "risk_score": float(s.risk_score or 0),
            }
            for s in rows
        ]
    )


def get_red_flags_summary(session: Session, limit: int = 20) -> pd.DataFrame:
    """Get recent unresolved red flags."""
    stmt = (
        select(RedFlag)
        .where(RedFlag.resolved_at.is_(None))
        .order_by(RedFlag.detected_at.desc())
        .limit(limit)
    )
    rows = session.execute(stmt).scalars().all()
    if not rows:
        return pd.DataFrame(
            columns=["ticker", "flag_type", "severity", "description", "detected_at"]
        )
    return pd.DataFrame(
        [
            {
                "ticker": r.ticker,
                "flag_type": r.flag_type.value,
                "severity": r.severity.value,
                "description": r.description,
                "detected_at": r.detected_at,
            }
            for r in rows
        ]
    )


def get_tier_distribution(session: Session) -> pd.DataFrame:
    """Get count of latest scores by confidence tier."""
    latest_sub = (
        select(Score.ticker, func.max(Score.scored_at).label("max_scored_at"))
        .group_by(Score.ticker)
        .subquery()
    )
    stmt = (
        select(Score.confidence_tier, func.count().label("count"))
        .join(
            latest_sub,
            (Score.ticker == latest_sub.c.ticker)
            & (Score.scored_at == latest_sub.c.max_scored_at),
        )
        .group_by(Score.confidence_tier)
    )
    rows = session.execute(stmt).all()
    if not rows:
        return pd.DataFrame(columns=["tier", "count"])
    return pd.DataFrame(
        [{"tier": r[0].value if r[0] else "?", "count": r[1]} for r in rows]
    )
