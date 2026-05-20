"""Red Flag Engine — orchestrates all detectors and produces flags + exclusions."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from penny_pipeline.red_flags.detectors import (
    InsiderSellingDetector,
    PromotionalCampaignDetector,
    PumpAndDumpDetector,
    ShellCompanyFilter,
    WashTradingDetector,
)
from penny_pipeline.red_flags.review_queue import ReviewQueue
from penny_pipeline.red_flags.types import (
    CompanyFinancials,
    InsiderTransaction,
    PriceBar,
    RedFlagResult,
    TradeRecord,
)

logger = logging.getLogger(__name__)


@dataclass
class ScanInput:
    ticker: str
    price_history: list[PriceBar] = field(default_factory=list)
    social_mention_count: int = 0
    social_avg_mentions: float = 0.0
    has_otc_promo_flag: bool = False
    promotional_texts: list[str] = field(default_factory=list)
    financials: CompanyFinancials | None = None
    insider_transactions: list[InsiderTransaction] = field(default_factory=list)
    trades: list[TradeRecord] = field(default_factory=list)


@dataclass
class ScanResult:
    ticker: str
    flags: list[RedFlagResult] = field(default_factory=list)
    auto_excluded: bool = False
    exclusion_reasons: list[str] = field(default_factory=list)


class RedFlagEngine:
    """Runs all detectors against a stock and produces flags + review queue items."""

    def __init__(
        self,
        review_queue: ReviewQueue | None = None,
        pump_detector: PumpAndDumpDetector | None = None,
        promo_detector: PromotionalCampaignDetector | None = None,
        shell_filter: ShellCompanyFilter | None = None,
        insider_detector: InsiderSellingDetector | None = None,
        wash_detector: WashTradingDetector | None = None,
    ):
        self.review_queue = review_queue or ReviewQueue()
        self.pump_detector = pump_detector or PumpAndDumpDetector()
        self.promo_detector = promo_detector or PromotionalCampaignDetector()
        self.shell_filter = shell_filter or ShellCompanyFilter()
        self.insider_detector = insider_detector or InsiderSellingDetector()
        self.wash_detector = wash_detector or WashTradingDetector()

    def scan(self, input: ScanInput) -> ScanResult:
        result = ScanResult(ticker=input.ticker)

        pump_flag = self.pump_detector.detect(
            ticker=input.ticker,
            price_history=input.price_history,
            social_mention_count=input.social_mention_count,
            social_avg_mentions=input.social_avg_mentions,
        )
        if pump_flag:
            result.flags.append(pump_flag)

        promo_flag = self.promo_detector.detect(
            ticker=input.ticker,
            has_otc_promo_flag=input.has_otc_promo_flag,
            promotional_texts=input.promotional_texts,
        )
        if promo_flag:
            result.flags.append(promo_flag)

        if input.financials:
            shell_flag = self.shell_filter.detect(input.financials)
            if shell_flag:
                result.flags.append(shell_flag)

        insider_flag = self.insider_detector.detect(
            ticker=input.ticker,
            transactions=input.insider_transactions,
        )
        if insider_flag:
            result.flags.append(insider_flag)

        wash_flag = self.wash_detector.detect(
            ticker=input.ticker,
            trades=input.trades,
        )
        if wash_flag:
            result.flags.append(wash_flag)

        for flag in result.flags:
            if flag.auto_exclude:
                result.auto_excluded = True
                result.exclusion_reasons.append(
                    f"{flag.flag_type.value}: {flag.description}"
                )
            self.review_queue.enqueue(flag)

        if result.flags:
            logger.info(
                "Scan %s: %d flags, auto_exclude=%s",
                input.ticker,
                len(result.flags),
                result.auto_excluded,
            )

        return result

    def scan_universe(self, inputs: list[ScanInput]) -> list[ScanResult]:
        results = []
        for inp in inputs:
            results.append(self.scan(inp))
        excluded = [r for r in results if r.auto_excluded]
        flagged = [r for r in results if r.flags and not r.auto_excluded]
        clean = [r for r in results if not r.flags]
        logger.info(
            "Universe scan complete: %d stocks, %d excluded, %d flagged, %d clean",
            len(results),
            len(excluded),
            len(flagged),
            len(clean),
        )
        return results
