"""Prefect flows for daily penny stock pipeline orchestration."""

from __future__ import annotations

import logging
import time
from datetime import date, datetime, timedelta, timezone

import numpy as np
from prefect import flow, task
from prefect.tasks import exponential_backoff
from sqlalchemy import select
from sqlalchemy.orm import Session

from penny_pipeline.config import Settings
from penny_pipeline.db.models import (
    Alert,
    AlertSeverity,
    ConfidenceTier,
    Position,
    Score,
    Stock,
    UniverseStatus,
)
from penny_pipeline.db.session import get_session_factory
from penny_pipeline.market_data.client import MarketDataClient
from penny_pipeline.orchestration.alerts import (
    AlertDispatcher,
    alert_pipeline_failure,
    alert_pipeline_health,
    alert_stop_loss,
    alert_tier_change,
)
from penny_pipeline.red_flags.engine import RedFlagEngine, ScanInput
from penny_pipeline.red_flags.types import PriceBar
from penny_pipeline.scoring.composite import ScoringWeights
from penny_pipeline.scoring.engine import ScoringResult, score_ticker
from penny_pipeline.scoring.fundamental import FundamentalData
from penny_pipeline.scoring.catalyst import CatalystData
from penny_pipeline.scoring.persistence import store_score
from penny_pipeline.scoring.risk import RiskData
from penny_pipeline.universe.refresh import refresh_universe

logger = logging.getLogger(__name__)


@task(
    name="refresh-universe",
    retries=3,
    retry_delay_seconds=exponential_backoff(backoff_factor=10),
    retry_jitter_factor=0.5,
)
def refresh_universe_task(settings: Settings) -> dict[str, int]:
    """Refresh the stock universe from EDGAR and apply filters."""
    factory = get_session_factory(settings)
    session = factory()
    try:
        stats = refresh_universe(session, settings, fetch_filings=True)
        logger.info("Universe refresh: %s", stats)
        return stats
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@task(
    name="collect-market-data",
    retries=3,
    retry_delay_seconds=exponential_backoff(backoff_factor=10),
    retry_jitter_factor=0.5,
)
def collect_market_data_task(settings: Settings) -> dict[str, int]:
    """Fetch latest OHLCV bars and quotes for all active tickers."""
    factory = get_session_factory(settings)
    session = factory()
    client = MarketDataClient(settings)

    try:
        active_stocks = (
            session.execute(select(Stock).where(Stock.status == UniverseStatus.ACTIVE))
            .scalars()
            .all()
        )
        if not active_stocks:
            logger.warning("No active stocks to fetch market data for")
            return {"tickers": 0, "bars": 0, "quotes": 0}

        to_date = date.today()
        from_date = to_date - timedelta(days=90)

        bars_total = 0
        quotes_total = 0

        for stock in active_stocks:
            bars = client.get_daily_bars(stock.ticker, from_date, to_date)
            bars_total += len(bars)

            if bars:
                stock.last_price = bars[-1].close
                stock.avg_daily_volume = int(
                    sum(b.volume for b in bars[-20:]) / min(len(bars), 20)
                )

            quote = client.get_quote_snapshot(stock.ticker)
            if quote:
                quotes_total += 1
                if quote.bid > 0 and quote.ask > 0:
                    spread = (quote.ask - quote.bid) / ((quote.ask + quote.bid) / 2) * 100
                    stock.bid_ask_spread_pct = round(spread, 4)

        session.commit()
        stats = {"tickers": len(active_stocks), "bars": bars_total, "quotes": quotes_total}
        logger.info("Market data collected: %s", stats)
        return stats
    except Exception:
        session.rollback()
        raise
    finally:
        client.close()
        session.close()


@task(
    name="score-universe",
    retries=2,
    retry_delay_seconds=exponential_backoff(backoff_factor=10),
)
def score_universe_task(settings: Settings) -> list[ScoringResult]:
    """Score all active stocks and persist results."""
    factory = get_session_factory(settings)
    session = factory()
    client = MarketDataClient(settings)

    weights = ScoringWeights(
        fundamental=settings.scoring_weight_fundamental,
        technical=settings.scoring_weight_technical,
        catalyst=settings.scoring_weight_catalyst,
        risk=settings.scoring_weight_risk,
    )

    try:
        active_stocks = (
            session.execute(select(Stock).where(Stock.status == UniverseStatus.ACTIVE))
            .scalars()
            .all()
        )

        to_date = date.today()
        from_date = to_date - timedelta(days=90)
        results: list[ScoringResult] = []

        for stock in active_stocks:
            bars = client.get_daily_bars(stock.ticker, from_date, to_date)
            closes = np.array([b.close for b in bars]) if bars else np.array([])
            volumes = np.array([b.volume for b in bars]) if bars else np.array([])

            result = score_ticker(
                ticker=stock.ticker,
                fundamental_data=FundamentalData(),
                closes=closes,
                volumes=volumes,
                catalyst_data=CatalystData(),
                risk_data=RiskData(),
                weights=weights,
            )

            store_score(session, result)
            results.append(result)

        session.commit()
        logger.info("Scored %d stocks", len(results))
        return results
    except Exception:
        session.rollback()
        raise
    finally:
        client.close()
        session.close()


@task(name="detect-tier-changes")
def detect_tier_changes_task(
    settings: Settings,
    current_results: list[ScoringResult],
) -> list[dict[str, str | float]]:
    """Compare current scores against previous scores to detect tier changes."""
    factory = get_session_factory(settings)
    session = factory()

    try:
        changes: list[dict[str, str | float]] = []
        dispatcher = AlertDispatcher(settings)

        for result in current_results:
            previous = (
                session.execute(
                    select(Score)
                    .where(Score.ticker == result.ticker)
                    .where(Score.scored_at < result.scored_at)
                    .order_by(Score.scored_at.desc())
                    .limit(1)
                )
                .scalars()
                .first()
            )

            if previous and previous.confidence_tier != result.confidence_tier:
                old_tier = previous.confidence_tier.value if previous.confidence_tier else "?"
                new_tier = result.confidence_tier.value
                change = {
                    "ticker": result.ticker,
                    "old_tier": old_tier,
                    "new_tier": new_tier,
                    "composite_score": result.composite_score,
                }
                changes.append(change)

                alert_tier_change(
                    dispatcher,
                    ticker=result.ticker,
                    old_tier=old_tier,
                    new_tier=new_tier,
                    composite_score=result.composite_score,
                )

                session.add(
                    Alert(
                        alert_type="tier_change",
                        severity=AlertSeverity.WARNING,
                        ticker=result.ticker,
                        message=f"Tier changed {old_tier} → {new_tier} (score={result.composite_score:.1f})",
                    )
                )

        session.commit()
        dispatcher.close()

        if changes:
            logger.info("Tier changes detected: %d", len(changes))
        return changes
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@task(name="check-stop-losses")
def check_stop_losses_task(settings: Settings, stop_loss_pct: float = 15.0) -> int:
    """Check open positions against stop-loss thresholds."""
    factory = get_session_factory(settings)
    session = factory()

    try:
        open_positions = (
            session.execute(select(Position).where(Position.status == "open"))
            .scalars()
            .all()
        )

        dispatcher = AlertDispatcher(settings)
        triggered = 0

        for pos in open_positions:
            if pos.avg_entry_price and pos.current_price and pos.avg_entry_price > 0:
                loss_pct = float(
                    (pos.avg_entry_price - pos.current_price)
                    / pos.avg_entry_price
                    * 100
                )
                if loss_pct >= stop_loss_pct:
                    triggered += 1
                    alert_stop_loss(
                        dispatcher,
                        ticker=pos.ticker,
                        entry_price=float(pos.avg_entry_price),
                        current_price=float(pos.current_price),
                        loss_pct=loss_pct,
                    )
                    session.add(
                        Alert(
                            alert_type="stop_loss",
                            severity=AlertSeverity.CRITICAL,
                            ticker=pos.ticker,
                            message=f"Stop-loss {loss_pct:.1f}% (entry={pos.avg_entry_price}, current={pos.current_price})",
                        )
                    )

        session.commit()
        dispatcher.close()
        return triggered
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@task(
    name="red-flag-scan",
    retries=2,
    retry_delay_seconds=exponential_backoff(backoff_factor=10),
)
def red_flag_scan_task(settings: Settings) -> dict[str, int]:
    """Run red flag detectors against all active stocks."""
    factory = get_session_factory(settings)
    session = factory()
    client = MarketDataClient(settings)
    engine = RedFlagEngine()

    try:
        active_stocks = (
            session.execute(select(Stock).where(Stock.status == UniverseStatus.ACTIVE))
            .scalars()
            .all()
        )

        to_date = date.today()
        from_date = to_date - timedelta(days=90)

        inputs: list[ScanInput] = []
        for stock in active_stocks:
            bars = client.get_daily_bars(stock.ticker, from_date, to_date)
            price_history = [
                PriceBar(
                    date=b.date,
                    open=b.open,
                    high=b.high,
                    low=b.low,
                    close=b.close,
                    volume=b.volume,
                )
                for b in bars
            ]
            inputs.append(ScanInput(ticker=stock.ticker, price_history=price_history))

        results = engine.scan_universe(inputs)

        total_flags = sum(len(r.flags) for r in results)
        excluded = sum(1 for r in results if r.auto_excluded)

        for result in results:
            if result.auto_excluded:
                stock_row = (
                    session.execute(select(Stock).where(Stock.ticker == result.ticker))
                    .scalars()
                    .first()
                )
                if stock_row:
                    stock_row.status = UniverseStatus.EXCLUDED
                    stock_row.exclusion_reason = "; ".join(result.exclusion_reasons)

        session.commit()
        stats = {"flags": total_flags, "excluded": excluded, "scanned": len(inputs)}
        logger.info("Red flag scan: %s", stats)
        return stats
    except Exception:
        session.rollback()
        raise
    finally:
        client.close()
        session.close()


@flow(name="daily-pipeline", log_prints=True)
def daily_pipeline(settings: Settings | None = None) -> dict[str, object]:
    """Main daily pipeline flow: collect → score → rank → scan → alert.

    Designed to run on a schedule during market hours (6 AM – 6 PM ET).
    Each stage has independent retry logic; persistent failures alert via webhook.
    """
    if settings is None:
        settings = Settings()

    start_time = time.monotonic()
    dispatcher = AlertDispatcher(settings)
    run_stats: dict[str, object] = {}

    try:
        universe_stats = refresh_universe_task(settings)
        run_stats["universe"] = universe_stats
    except Exception as exc:
        alert_pipeline_failure(dispatcher, "refresh-universe", str(exc), settings.max_retry_attempts, settings.max_retry_attempts)
        run_stats["universe"] = {"error": str(exc)}

    try:
        market_stats = collect_market_data_task(settings)
        run_stats["market_data"] = market_stats
    except Exception as exc:
        alert_pipeline_failure(dispatcher, "collect-market-data", str(exc), settings.max_retry_attempts, settings.max_retry_attempts)
        run_stats["market_data"] = {"error": str(exc)}

    scoring_results: list[ScoringResult] = []
    try:
        scoring_results = score_universe_task(settings)
        run_stats["scoring"] = {"stocks_scored": len(scoring_results)}
    except Exception as exc:
        alert_pipeline_failure(dispatcher, "score-universe", str(exc), settings.max_retry_attempts, settings.max_retry_attempts)
        run_stats["scoring"] = {"error": str(exc)}

    tier_changes: list[dict[str, str | float]] = []
    if scoring_results:
        try:
            tier_changes = detect_tier_changes_task(settings, scoring_results)
            run_stats["tier_changes"] = tier_changes
        except Exception as exc:
            alert_pipeline_failure(dispatcher, "detect-tier-changes", str(exc), 1, 1)
            run_stats["tier_changes"] = {"error": str(exc)}

    try:
        stop_count = check_stop_losses_task(settings)
        run_stats["stop_losses_triggered"] = stop_count
    except Exception as exc:
        alert_pipeline_failure(dispatcher, "check-stop-losses", str(exc), 1, 1)
        run_stats["stop_losses_triggered"] = {"error": str(exc)}

    try:
        flag_stats = red_flag_scan_task(settings)
        run_stats["red_flags"] = flag_stats
    except Exception as exc:
        alert_pipeline_failure(dispatcher, "red-flag-scan", str(exc), settings.max_retry_attempts, settings.max_retry_attempts)
        run_stats["red_flags"] = {"error": str(exc)}

    duration = time.monotonic() - start_time
    run_stats["duration_seconds"] = round(duration, 1)

    flags_count = 0
    if isinstance(run_stats.get("red_flags"), dict) and "flags" in run_stats["red_flags"]:
        flags_count = run_stats["red_flags"]["flags"]

    alert_pipeline_health(
        dispatcher,
        stocks_scored=len(scoring_results),
        flags_raised=flags_count,
        tier_changes=len(tier_changes),
        duration_seconds=duration,
    )

    dispatcher.close()
    logger.info("Daily pipeline complete: %s", run_stats)
    return run_stats


@flow(name="scoring-only", log_prints=True)
def scoring_only_pipeline(settings: Settings | None = None) -> list[ScoringResult]:
    """Lightweight flow that only runs scoring + tier change detection."""
    if settings is None:
        settings = Settings()

    results = score_universe_task(settings)
    if results:
        detect_tier_changes_task(settings, results)
    return results


@flow(name="market-data-only", log_prints=True)
def market_data_only_pipeline(settings: Settings | None = None) -> dict[str, int]:
    """Lightweight flow that only collects market data."""
    if settings is None:
        settings = Settings()
    return collect_market_data_task(settings)
