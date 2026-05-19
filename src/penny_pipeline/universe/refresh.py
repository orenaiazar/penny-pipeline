from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from penny_pipeline.config import Settings
from penny_pipeline.db.models import Stock, UniverseStatus
from penny_pipeline.edgar.ingestion import bulk_ingest_from_edgar
from penny_pipeline.universe.filters import StockCandidate, apply_filters

logger = logging.getLogger(__name__)


def refresh_universe(
    session: Session,
    settings: Settings | None = None,
    fetch_filings: bool = True,
    max_companies: int | None = None,
) -> dict[str, int]:
    if settings is None:
        settings = Settings()

    stats: dict[str, int] = {
        "companies_loaded": 0,
        "filings_stored": 0,
        "active": 0,
        "excluded": 0,
    }

    if fetch_filings:
        ingest_stats = bulk_ingest_from_edgar(session, settings, max_stocks=max_companies)
        stats["companies_loaded"] = ingest_stats["companies_loaded"]
        stats["filings_stored"] = ingest_stats["filings_stored"]

    stocks = session.execute(select(Stock)).scalars().all()

    for stock in stocks:
        candidate = StockCandidate(
            ticker=stock.ticker,
            company_name=stock.company_name,
            exchange=stock.exchange,
            last_price=stock.last_price,
            market_cap=stock.market_cap,
            avg_daily_volume=stock.avg_daily_volume,
            sec_filing_count=stock.sec_filing_count,
            bid_ask_spread_pct=stock.bid_ask_spread_pct,
        )
        status, reason = apply_filters(candidate)
        stock.status = status
        stock.exclusion_reason = reason

        if status == UniverseStatus.ACTIVE:
            stats["active"] += 1
        else:
            stats["excluded"] += 1

    session.commit()
    logger.info("Universe refresh complete: %s", stats)
    return stats
