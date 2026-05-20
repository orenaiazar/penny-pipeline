"""Prefect flows for Interactive Brokers realtime data ingestion."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from prefect import flow, task
from prefect.tasks import exponential_backoff

from penny_pipeline.config import Settings
from penny_pipeline.db.models import Stock, UniverseStatus
from penny_pipeline.db.session import get_session_factory
from penny_pipeline.ib.client import IBClient, IBConnectionError
from penny_pipeline.ib.ingestion import store_ib_quotes, store_option_chain
from sqlalchemy import select

logger = logging.getLogger(__name__)


@task(
    name="ib-quote-snapshot",
    retries=2,
    retry_delay_seconds=exponential_backoff(backoff_factor=5),
)
def snapshot_ib_quotes(settings: Settings, tickers: list[str]) -> int:
    """Fetch realtime quote snapshots for active tickers and persist them."""
    if not tickers:
        return 0

    client = IBClient(settings)
    factory = get_session_factory(settings)
    session = factory()
    try:
        quotes = client.get_quotes(tickers)
        count = store_ib_quotes(session, quotes)
        session.commit()
        logger.info("Stored %d IB quotes for %d tickers", count, len(tickers))
        return count
    except IBConnectionError as exc:
        logger.error("IB connection failed: %s", exc)
        return 0
    except Exception:
        session.rollback()
        raise
    finally:
        client.disconnect()
        session.close()


@task(
    name="ib-option-chain",
    retries=1,
    retry_delay_seconds=30,
)
def snapshot_option_chain(settings: Settings, ticker: str) -> int:
    """Fetch option chain snapshot for a single ticker and persist it."""
    client = IBClient(settings)
    factory = get_session_factory(settings)
    session = factory()
    try:
        chain = client.get_option_chain(ticker)
        if chain is None:
            logger.info("No option chain available for %s", ticker)
            return 0
        count = store_option_chain(session, chain)
        session.commit()
        logger.info("Stored %d option contracts for %s", count, ticker)
        return count
    except IBConnectionError as exc:
        logger.error("IB connection failed for option chain %s: %s", ticker, exc)
        return 0
    except Exception:
        session.rollback()
        raise
    finally:
        client.disconnect()
        session.close()


@flow(name="ib-realtime-ingest", log_prints=True)
def ib_realtime_ingest_flow(settings: Settings | None = None) -> dict[str, int]:
    """Main flow: snapshot quotes for all active universe tickers via IB API."""
    if settings is None:
        settings = Settings()

    factory = get_session_factory(settings)
    session = factory()
    try:
        tickers = (
            session.execute(
                select(Stock.ticker).where(Stock.status == UniverseStatus.ACTIVE)
            )
            .scalars()
            .all()
        )
    finally:
        session.close()

    tickers = list(tickers)
    if not tickers:
        logger.warning("No active tickers found; skipping IB ingest")
        return {"quotes": 0, "tickers": 0}

    # Batch into groups of 50 to respect IB rate limits
    batch_size = 50
    total_quotes = 0
    for i in range(0, len(tickers), batch_size):
        batch = tickers[i : i + batch_size]
        total_quotes += snapshot_ib_quotes(settings, batch)

    return {"quotes": total_quotes, "tickers": len(tickers)}
