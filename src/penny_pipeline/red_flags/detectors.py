"""Red flag detectors — each implements one manipulation detection strategy."""

from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta

from penny_pipeline.red_flags.types import (
    CompanyFinancials,
    FlagType,
    InsiderTransaction,
    PriceBar,
    RedFlagResult,
    Severity,
    TradeRecord,
)

logger = logging.getLogger(__name__)

VAGUE_DESCRIPTION_PATTERNS = [
    r"\bconsulting\b",
    r"\badvisory\b",
    r"\bholdings?\b",
    r"\bdiverse\s+business\b",
    r"\bvarious\s+(business|industry|sector)",
    r"\bseeking\s+(acquisition|merger|business\s+combination)",
    r"\bblank\s+check\b",
    r"\bspecial\s+purpose\b",
    r"\bno\s+(significant\s+)?operations?\b",
    r"\bdevelopment\s+stage\b",
]


class PumpAndDumpDetector:
    """Price >50% in 5 days + volume >5x avg + social spike = auto-flag."""

    def __init__(
        self,
        price_change_threshold: float = 0.50,
        volume_multiplier_threshold: float = 5.0,
        lookback_days: int = 5,
        avg_volume_window: int = 20,
    ):
        self.price_change_threshold = price_change_threshold
        self.volume_multiplier_threshold = volume_multiplier_threshold
        self.lookback_days = lookback_days
        self.avg_volume_window = avg_volume_window

    def detect(
        self,
        ticker: str,
        price_history: list[PriceBar],
        social_mention_count: int = 0,
        social_avg_mentions: float = 0.0,
    ) -> RedFlagResult | None:
        if len(price_history) < self.avg_volume_window + self.lookback_days:
            return None

        sorted_bars = sorted(price_history, key=lambda b: b.date)
        recent = sorted_bars[-self.lookback_days :]
        baseline = sorted_bars[-(self.avg_volume_window + self.lookback_days) : -self.lookback_days]

        if not baseline or not recent:
            return None

        start_price = recent[0].open
        end_price = recent[-1].close
        if start_price <= 0:
            return None

        price_change = (end_price - start_price) / start_price
        avg_volume = sum(b.volume for b in baseline) / len(baseline)
        recent_avg_volume = sum(b.volume for b in recent) / len(recent)
        volume_ratio = recent_avg_volume / avg_volume if avg_volume > 0 else 0

        social_spike = False
        if social_avg_mentions > 0 and social_mention_count > social_avg_mentions * 3:
            social_spike = True

        price_flagged = price_change >= self.price_change_threshold
        volume_flagged = volume_ratio >= self.volume_multiplier_threshold

        if not price_flagged or not volume_flagged:
            return None

        severity = Severity.CRITICAL if social_spike else Severity.HIGH
        auto_exclude = social_spike

        evidence = (
            f"price_change={price_change:.1%}, "
            f"volume_ratio={volume_ratio:.1f}x, "
            f"social_spike={social_spike}"
        )

        return RedFlagResult(
            ticker=ticker,
            flag_type=FlagType.PUMP_AND_DUMP,
            severity=severity,
            description=(
                f"Pump-and-dump pattern: price up {price_change:.0%} in "
                f"{self.lookback_days} days with {volume_ratio:.1f}x average volume"
            ),
            evidence=evidence,
            auto_exclude=auto_exclude,
        )


class PromotionalCampaignDetector:
    """OTC Markets promo flags, paid IR disclaimers."""

    PROMO_KEYWORDS = [
        "paid advertisement",
        "paid promotion",
        "compensated",
        "investor relations",
        "stock promotion",
        "promotional campaign",
        "third party",
        "disclaimer",
        "not responsible for",
        "forward-looking statements",
        "small cap",
        "penny stock",
        "otc",
        "promotional activity",
    ]

    def detect(
        self,
        ticker: str,
        has_otc_promo_flag: bool = False,
        promotional_texts: list[str] | None = None,
    ) -> RedFlagResult | None:
        triggers: list[str] = []

        if has_otc_promo_flag:
            triggers.append("OTC Markets promotional flag active")

        for text in promotional_texts or []:
            lower = text.lower()
            matched = [kw for kw in self.PROMO_KEYWORDS if kw in lower]
            if len(matched) >= 2:
                triggers.append(f"Paid promo keywords detected: {', '.join(matched[:3])}")

        if not triggers:
            return None

        severity = Severity.HIGH if has_otc_promo_flag else Severity.MEDIUM

        return RedFlagResult(
            ticker=ticker,
            flag_type=FlagType.PROMOTIONAL_CAMPAIGN,
            severity=severity,
            description=f"Promotional campaign detected: {'; '.join(triggers)}",
            evidence=f"trigger_count={len(triggers)}, otc_promo={has_otc_promo_flag}",
            auto_exclude=has_otc_promo_flag,
        )


class ShellCompanyFilter:
    """Revenue <$100K + cash from offering + vague description = exclude."""

    def __init__(
        self,
        revenue_threshold: float = 100_000,
        financing_ratio_threshold: float = 0.8,
        vague_keyword_threshold: int = 2,
    ):
        self.revenue_threshold = revenue_threshold
        self.financing_ratio_threshold = financing_ratio_threshold
        self.vague_keyword_threshold = vague_keyword_threshold

    def detect(self, financials: CompanyFinancials) -> RedFlagResult | None:
        triggers: list[str] = []

        if financials.revenue < self.revenue_threshold:
            triggers.append(f"Revenue ${financials.revenue:,.0f} < ${self.revenue_threshold:,.0f}")

        total_cash = abs(financials.cash_from_operations) + abs(financials.cash_from_financing)
        if total_cash > 0:
            financing_ratio = abs(financials.cash_from_financing) / total_cash
            if financing_ratio >= self.financing_ratio_threshold:
                triggers.append(f"Financing ratio {financing_ratio:.0%} of total cash flow")

        vague_matches = self._count_vague_description(financials.business_description)
        if vague_matches >= self.vague_keyword_threshold:
            triggers.append(f"{vague_matches} vague description patterns matched")

        if not financials.has_real_products:
            triggers.append("No identifiable real products or services")

        if len(triggers) < 2:
            return None

        auto_exclude = len(triggers) >= 3

        return RedFlagResult(
            ticker=financials.ticker,
            flag_type=FlagType.SHELL_COMPANY,
            severity=Severity.CRITICAL if auto_exclude else Severity.HIGH,
            description=f"Shell company indicators: {'; '.join(triggers)}",
            evidence=f"trigger_count={len(triggers)}, triggers={triggers}",
            auto_exclude=auto_exclude,
        )

    def _count_vague_description(self, description: str) -> int:
        lower = description.lower()
        return sum(1 for pat in VAGUE_DESCRIPTION_PATTERNS if re.search(pat, lower))


class InsiderSellingDetector:
    """3+ insiders selling >10% holdings in 30 days = downgrade."""

    def __init__(
        self,
        min_insiders: int = 3,
        holding_pct_threshold: float = 0.10,
        lookback_days: int = 30,
    ):
        self.min_insiders = min_insiders
        self.holding_pct_threshold = holding_pct_threshold
        self.lookback_days = lookback_days

    def detect(
        self,
        ticker: str,
        transactions: list[InsiderTransaction],
        as_of: datetime | None = None,
    ) -> RedFlagResult | None:
        if as_of is None:
            as_of = datetime.now(UTC)

        cutoff = (as_of - timedelta(days=self.lookback_days)).date()

        recent_sales = [
            t
            for t in transactions
            if t.ticker == ticker
            and t.is_sale
            and t.transaction_date >= cutoff
        ]

        significant_sellers: list[str] = []
        by_insider: dict[str, list[InsiderTransaction]] = defaultdict(list)
        for txn in recent_sales:
            by_insider[txn.insider_name].append(txn)

        for insider_name, txns in by_insider.items():
            total_sold = sum(t.shares_traded for t in txns)
            latest = max(txns, key=lambda t: t.transaction_date)
            total_before = latest.shares_held_after + total_sold
            if total_before > 0:
                pct_sold = total_sold / total_before
                if pct_sold >= self.holding_pct_threshold:
                    significant_sellers.append(
                        f"{insider_name} ({latest.title}): sold {pct_sold:.0%}"
                    )

        if len(significant_sellers) < self.min_insiders:
            return None

        return RedFlagResult(
            ticker=ticker,
            flag_type=FlagType.INSIDER_SELLING_CLUSTER,
            severity=Severity.HIGH,
            description=(
                f"Insider selling cluster: {len(significant_sellers)} insiders sold "
                f">{self.holding_pct_threshold:.0%} of holdings in {self.lookback_days} days"
            ),
            evidence=f"sellers={significant_sellers}",
            auto_exclude=False,
        )


class WashTradingDetector:
    """Repetitive round-lot patterns at consistent intervals."""

    def __init__(
        self,
        min_round_lot_ratio: float = 0.6,
        min_interval_consistency: float = 0.7,
        min_trade_count: int = 10,
        round_lot_sizes: tuple[int, ...] = (100, 500, 1000, 5000, 10000),
    ):
        self.min_round_lot_ratio = min_round_lot_ratio
        self.min_interval_consistency = min_interval_consistency
        self.min_trade_count = min_trade_count
        self.round_lot_sizes = round_lot_sizes

    def detect(
        self,
        ticker: str,
        trades: list[TradeRecord],
    ) -> RedFlagResult | None:
        ticker_trades = sorted(
            [t for t in trades if t.ticker == ticker],
            key=lambda t: t.timestamp,
        )

        if len(ticker_trades) < self.min_trade_count:
            return None

        round_lot_count = sum(
            1 for t in ticker_trades if t.size in self.round_lot_sizes
        )
        round_lot_ratio = round_lot_count / len(ticker_trades)

        interval_score = self._interval_consistency(ticker_trades)

        size_counter = Counter(t.size for t in ticker_trades)
        most_common_size, most_common_count = size_counter.most_common(1)[0]
        repetition_ratio = most_common_count / len(ticker_trades)

        flagged = (
            round_lot_ratio >= self.min_round_lot_ratio
            and interval_score >= self.min_interval_consistency
        )

        if not flagged:
            return None

        severity = Severity.HIGH if repetition_ratio > 0.5 else Severity.MEDIUM

        return RedFlagResult(
            ticker=ticker,
            flag_type=FlagType.WASH_TRADING,
            severity=severity,
            description=(
                f"Wash trading pattern: {round_lot_ratio:.0%} round lots, "
                f"{interval_score:.0%} interval consistency, "
                f"most common size={most_common_size}"
            ),
            evidence=(
                f"round_lot_ratio={round_lot_ratio:.2f}, "
                f"interval_consistency={interval_score:.2f}, "
                f"repetition_ratio={repetition_ratio:.2f}, "
                f"trade_count={len(ticker_trades)}"
            ),
            auto_exclude=False,
        )

    def _interval_consistency(self, trades: list[TradeRecord]) -> float:
        if len(trades) < 3:
            return 0.0

        intervals = [
            (trades[i + 1].timestamp - trades[i].timestamp).total_seconds()
            for i in range(len(trades) - 1)
        ]

        if not intervals:
            return 0.0

        median_interval = sorted(intervals)[len(intervals) // 2]
        if median_interval == 0:
            return 1.0

        tolerance = median_interval * 0.25
        consistent_count = sum(
            1 for iv in intervals if abs(iv - median_interval) <= tolerance
        )

        return consistent_count / len(intervals)
