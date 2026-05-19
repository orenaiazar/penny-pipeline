"""Universe filtering engine — hard exclusion filters per Section 2.1 of the framework."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal

from penny_pipeline.db.models import Exchange, UniverseStatus

logger = logging.getLogger(__name__)

PRICE_MIN = Decimal("0.50")
PRICE_MAX = Decimal("5.00")
MARKET_CAP_MIN = Decimal("10_000_000")
MARKET_CAP_MAX = Decimal("300_000_000")
MIN_AVG_DAILY_VOLUME = 50_000
ALLOWED_EXCHANGES = {Exchange.NYSE, Exchange.NASDAQ, Exchange.NYSE_AMERICAN}
MIN_QUARTERS_FILED = 2
MAX_BID_ASK_SPREAD_PCT = Decimal("10.0")


@dataclass
class FilterResult:
    passed: bool
    reason: str | None = None


@dataclass
class StockCandidate:
    ticker: str
    company_name: str
    exchange: Exchange
    last_price: Decimal | None
    market_cap: Decimal | None
    avg_daily_volume: int | None
    sec_filing_count: int
    has_sec_suspension: bool = False
    has_going_concern: bool = False
    is_recent_reverse_merger: bool = False
    has_no_revenue_no_runway: bool = False
    is_shell_or_spac: bool = False
    bid_ask_spread_pct: Decimal | None = None


def check_price(candidate: StockCandidate) -> FilterResult:
    if candidate.last_price is None:
        return FilterResult(False, "no price data")
    if candidate.last_price < PRICE_MIN:
        return FilterResult(False, f"price ${candidate.last_price} below ${PRICE_MIN}")
    if candidate.last_price > PRICE_MAX:
        return FilterResult(False, f"price ${candidate.last_price} above ${PRICE_MAX}")
    return FilterResult(True)


def check_market_cap(candidate: StockCandidate) -> FilterResult:
    if candidate.market_cap is None:
        return FilterResult(False, "no market cap data")
    if candidate.market_cap < MARKET_CAP_MIN:
        return FilterResult(False, f"market cap ${candidate.market_cap:,.0f} below min")
    if candidate.market_cap > MARKET_CAP_MAX:
        return FilterResult(False, f"market cap ${candidate.market_cap:,.0f} above max")
    return FilterResult(True)


def check_volume(candidate: StockCandidate) -> FilterResult:
    if candidate.avg_daily_volume is None:
        return FilterResult(False, "no volume data")
    if candidate.avg_daily_volume < MIN_AVG_DAILY_VOLUME:
        return FilterResult(
            False,
            f"avg volume {candidate.avg_daily_volume:,} below {MIN_AVG_DAILY_VOLUME:,}",
        )
    return FilterResult(True)


def check_exchange(candidate: StockCandidate) -> FilterResult:
    if candidate.exchange not in ALLOWED_EXCHANGES:
        return FilterResult(False, f"exchange {candidate.exchange.value} not in allowed set")
    return FilterResult(True)


def check_filing_history(candidate: StockCandidate) -> FilterResult:
    if candidate.sec_filing_count < MIN_QUARTERS_FILED:
        return FilterResult(
            False,
            f"only {candidate.sec_filing_count} filings, need {MIN_QUARTERS_FILED}+",
        )
    return FilterResult(True)


def check_exclusions(candidate: StockCandidate) -> FilterResult:
    if candidate.has_sec_suspension:
        return FilterResult(False, "SEC trading suspension in last 24 months")
    if candidate.has_going_concern:
        return FilterResult(False, "going concern opinion in most recent audit")
    if candidate.is_recent_reverse_merger:
        return FilterResult(False, "reverse merger within last 6 months without audited financials")
    if candidate.has_no_revenue_no_runway:
        return FilterResult(False, "no revenue and no cash runway > 6 months")
    if candidate.is_shell_or_spac:
        return FilterResult(False, "shell company, blank-check, or SPAC below $2")
    return FilterResult(True)


def check_spread(candidate: StockCandidate) -> FilterResult:
    spread = candidate.bid_ask_spread_pct
    if spread is not None and spread > MAX_BID_ASK_SPREAD_PCT:
        return FilterResult(
            False,
            f"bid-ask spread {spread}% exceeds {MAX_BID_ASK_SPREAD_PCT}% limit",
        )
    return FilterResult(True)


ALL_FILTERS = [
    ("price", check_price),
    ("market_cap", check_market_cap),
    ("volume", check_volume),
    ("exchange", check_exchange),
    ("filing_history", check_filing_history),
    ("exclusions", check_exclusions),
    ("spread", check_spread),
]


def apply_filters(candidate: StockCandidate) -> tuple[UniverseStatus, str | None]:
    """Run all hard exclusion filters. Returns (status, exclusion_reason)."""
    for name, check_fn in ALL_FILTERS:
        result = check_fn(candidate)
        if not result.passed:
            logger.debug("%s excluded by %s: %s", candidate.ticker, name, result.reason)
            return UniverseStatus.EXCLUDED, result.reason
    return UniverseStatus.ACTIVE, None


def filter_candidates(
    candidates: list[StockCandidate],
) -> tuple[list[StockCandidate], list[tuple[StockCandidate, str]]]:
    """Filter a list of candidates. Returns (passed, rejected_with_reasons)."""
    passed: list[StockCandidate] = []
    rejected: list[tuple[StockCandidate, str]] = []

    for candidate in candidates:
        status, reason = apply_filters(candidate)
        if status == UniverseStatus.ACTIVE:
            passed.append(candidate)
        else:
            rejected.append((candidate, reason or "unknown"))

    logger.info(
        "Universe filter: %d passed, %d rejected out of %d candidates",
        len(passed),
        len(rejected),
        len(candidates),
    )
    return passed, rejected
