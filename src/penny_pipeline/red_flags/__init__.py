"""Red Flag and Fraud Detection Engine (Phase 3)."""

from penny_pipeline.red_flags.detectors import (
    InsiderSellingDetector,
    PromotionalCampaignDetector,
    PumpAndDumpDetector,
    ShellCompanyFilter,
    WashTradingDetector,
)
from penny_pipeline.red_flags.engine import RedFlagEngine
from penny_pipeline.red_flags.review_queue import ReviewQueue
from penny_pipeline.red_flags.types import RedFlagResult

__all__ = [
    "InsiderSellingDetector",
    "PromotionalCampaignDetector",
    "PumpAndDumpDetector",
    "RedFlagEngine",
    "RedFlagResult",
    "ReviewQueue",
    "ShellCompanyFilter",
    "WashTradingDetector",
]
