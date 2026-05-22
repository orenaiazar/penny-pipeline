"""Database queries for 3-strategy performance dashboard."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pandas as pd
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from penny_pipeline.db.models import (
    StrategySnapshot,
    StrategyTrade,
    TradingStrategy,
)

STRATEGY_LABELS = {
    TradingStrategy.OPTIONS_PREMIUM: "Options Premium",
    TradingStrategy.TREND_FOLLOWING: "Trend Following",
    TradingStrategy.MEAN_REVERSION: "Mean Reversion",
}

STRATEGY_COLORS = {
    "Options Premium": "#3b82f6",
    "Trend Following": "#22c55e",
    "Mean Reversion": "#f59e0b",
}


def get_latest_strategy_snapshots(session: Session) -> pd.DataFrame:
    """Get the most recent snapshot per strategy."""
    latest_sub = (
        select(
            StrategySnapshot.strategy,
            func.max(StrategySnapshot.snapshot_date).label("max_date"),
        )
        .group_by(StrategySnapshot.strategy)
        .subquery()
    )
    stmt = select(StrategySnapshot).join(
        latest_sub,
        (StrategySnapshot.strategy == latest_sub.c.strategy)
        & (StrategySnapshot.snapshot_date == latest_sub.c.max_date),
    )
    rows = session.execute(stmt).scalars().all()
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(
        [
            {
                "strategy": STRATEGY_LABELS.get(s.strategy, s.strategy.value),
                "snapshot_date": s.snapshot_date,
                "cumulative_pnl": float(s.cumulative_pnl or 0),
                "daily_pnl": float(s.daily_pnl or 0),
                "sharpe_ratio": float(s.sharpe_ratio) if s.sharpe_ratio else None,
                "max_drawdown_pct": float(s.max_drawdown_pct or 0),
                "current_drawdown_pct": float(s.current_drawdown_pct or 0),
                "win_rate": float(s.win_rate or 0),
                "trade_count": s.trade_count,
                "winning_trades": s.winning_trades,
                "losing_trades": s.losing_trades,
                "avg_win": float(s.avg_win or 0),
                "avg_loss": float(s.avg_loss or 0),
                "target_allocation_pct": float(s.target_allocation_pct or 0),
                "actual_allocation_pct": float(s.actual_allocation_pct or 0),
                "nav": float(s.nav or 0),
            }
            for s in rows
        ]
    )


def get_strategy_snapshots_range(
    session: Session,
    since: date | None = None,
    until: date | None = None,
) -> pd.DataFrame:
    """Get all snapshots in a date range for all strategies."""
    stmt = select(StrategySnapshot).order_by(
        StrategySnapshot.snapshot_date, StrategySnapshot.strategy
    )
    if since:
        stmt = stmt.where(StrategySnapshot.snapshot_date >= since)
    if until:
        stmt = stmt.where(StrategySnapshot.snapshot_date <= until)
    rows = session.execute(stmt).scalars().all()
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(
        [
            {
                "strategy": STRATEGY_LABELS.get(s.strategy, s.strategy.value),
                "snapshot_date": s.snapshot_date,
                "cumulative_pnl": float(s.cumulative_pnl or 0),
                "daily_pnl": float(s.daily_pnl or 0),
                "sharpe_ratio": float(s.sharpe_ratio) if s.sharpe_ratio else None,
                "max_drawdown_pct": float(s.max_drawdown_pct or 0),
                "current_drawdown_pct": float(s.current_drawdown_pct or 0),
                "win_rate": float(s.win_rate or 0),
                "trade_count": s.trade_count,
                "nav": float(s.nav or 0),
                "target_allocation_pct": float(s.target_allocation_pct or 0),
                "actual_allocation_pct": float(s.actual_allocation_pct or 0),
            }
            for s in rows
        ]
    )


def get_portfolio_combined_metrics(session: Session) -> dict:
    """Compute portfolio-level aggregate metrics from latest snapshots."""
    latest_sub = (
        select(
            StrategySnapshot.strategy,
            func.max(StrategySnapshot.snapshot_date).label("max_date"),
        )
        .group_by(StrategySnapshot.strategy)
        .subquery()
    )
    stmt = select(StrategySnapshot).join(
        latest_sub,
        (StrategySnapshot.strategy == latest_sub.c.strategy)
        & (StrategySnapshot.snapshot_date == latest_sub.c.max_date),
    )
    rows = session.execute(stmt).scalars().all()
    if not rows:
        return {}

    total_pnl = sum(float(s.cumulative_pnl or 0) for s in rows)
    total_daily_pnl = sum(float(s.daily_pnl or 0) for s in rows)
    total_nav = sum(float(s.nav or 0) for s in rows)
    total_trades = sum(s.trade_count for s in rows)

    sharpes = [float(s.sharpe_ratio) for s in rows if s.sharpe_ratio is not None]
    navs = [float(s.nav or 0) for s in rows]
    nav_total = sum(navs) if navs else 1
    weighted_sharpe = (
        sum(
            float(s.sharpe_ratio) * float(s.nav or 0)
            for s in rows
            if s.sharpe_ratio is not None
        )
        / nav_total
        if sharpes and nav_total > 0
        else None
    )

    worst_dd = min(float(s.current_drawdown_pct or 0) for s in rows)

    allocation_drift = []
    for s in rows:
        target = float(s.target_allocation_pct or 0)
        actual = float(s.actual_allocation_pct or 0)
        allocation_drift.append(
            {
                "strategy": STRATEGY_LABELS.get(s.strategy, s.strategy.value),
                "target": target,
                "actual": actual,
                "drift": actual - target,
            }
        )

    return {
        "total_pnl": total_pnl,
        "total_daily_pnl": total_daily_pnl,
        "total_nav": total_nav,
        "total_trades": total_trades,
        "weighted_sharpe": weighted_sharpe,
        "worst_drawdown": worst_dd,
        "allocation_drift": allocation_drift,
        "snapshot_date": max(s.snapshot_date for s in rows),
    }


def get_strategy_drawdown_series(session: Session, days: int = 60) -> pd.DataFrame:
    """Get drawdown time series for risk monitoring."""
    since = date.today() - timedelta(days=days)
    stmt = (
        select(StrategySnapshot)
        .where(StrategySnapshot.snapshot_date >= since)
        .order_by(StrategySnapshot.snapshot_date)
    )
    rows = session.execute(stmt).scalars().all()
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(
        [
            {
                "strategy": STRATEGY_LABELS.get(s.strategy, s.strategy.value),
                "snapshot_date": s.snapshot_date,
                "current_drawdown_pct": float(s.current_drawdown_pct or 0),
                "max_drawdown_pct": float(s.max_drawdown_pct or 0),
            }
            for s in rows
        ]
    )


def get_recent_strategy_trades(
    session: Session,
    strategy: TradingStrategy | None = None,
    limit: int = 50,
) -> pd.DataFrame:
    """Get recent trades, optionally filtered by strategy."""
    stmt = select(StrategyTrade).order_by(StrategyTrade.executed_at.desc()).limit(limit)
    if strategy:
        stmt = stmt.where(StrategyTrade.strategy == strategy)
    rows = session.execute(stmt).scalars().all()
    if not rows:
        return pd.DataFrame(
            columns=[
                "strategy",
                "ticker",
                "side",
                "quantity",
                "signal_price",
                "fill_price",
                "slippage_bps",
                "signal_score",
                "realized_pnl",
                "commission",
                "executed_at",
            ]
        )
    return pd.DataFrame(
        [
            {
                "strategy": STRATEGY_LABELS.get(t.strategy, t.strategy.value),
                "ticker": t.ticker,
                "side": t.side.value,
                "quantity": t.quantity,
                "signal_price": float(t.signal_price),
                "fill_price": float(t.fill_price),
                "slippage_bps": float(t.slippage_bps) if t.slippage_bps else 0.0,
                "signal_score": float(t.signal_score) if t.signal_score else None,
                "realized_pnl": float(t.realized_pnl) if t.realized_pnl else None,
                "commission": float(t.commission) if t.commission else 0.0,
                "executed_at": t.executed_at,
            }
            for t in rows
        ]
    )


def get_trade_summary_by_strategy(session: Session, days: int = 30) -> pd.DataFrame:
    """Aggregate trade statistics by strategy over the last N days."""
    since = datetime.now(UTC) - timedelta(days=days)
    stmt = (
        select(
            StrategyTrade.strategy,
            func.count().label("trade_count"),
            func.sum(StrategyTrade.realized_pnl).label("total_pnl"),
            func.avg(StrategyTrade.slippage_bps).label("avg_slippage"),
            func.avg(StrategyTrade.signal_score).label("avg_signal_score"),
            func.sum(
                case((StrategyTrade.realized_pnl > 0, 1), else_=0)
            ).label("winning"),
            func.sum(
                case((StrategyTrade.realized_pnl <= 0, 1), else_=0)
            ).label("losing"),
        )
        .where(StrategyTrade.executed_at >= since)
        .group_by(StrategyTrade.strategy)
    )
    rows = session.execute(stmt).all()
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(
        [
            {
                "strategy": STRATEGY_LABELS.get(r[0], r[0].value),
                "trade_count": r[1],
                "total_pnl": float(r[2] or 0),
                "avg_slippage_bps": float(r[3] or 0),
                "avg_signal_score": float(r[4] or 0),
                "winning": r[5],
                "losing": r[6],
                "win_rate": (r[5] / r[1] * 100) if r[1] > 0 else 0,
            }
            for r in rows
        ]
    )
