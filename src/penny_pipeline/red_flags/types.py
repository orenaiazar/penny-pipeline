"""Shared data types for the red flag detection engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from enum import Enum


class FlagType(Enum):
    PUMP_AND_DUMP = "PUMP_AND_DUMP"
    PROMOTIONAL_CAMPAIGN = "PROMOTIONAL_CAMPAIGN"
    SHELL_COMPANY = "SHELL_COMPANY"
    INSIDER_SELLING_CLUSTER = "INSIDER_SELLING_CLUSTER"
    WASH_TRADING = "WASH_TRADING"


class Severity(Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


@dataclass(frozen=True)
class RedFlagResult:
    ticker: str
    flag_type: FlagType
    severity: Severity
    description: str
    evidence: str
    auto_exclude: bool
    detected_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass
class PriceBar:
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: int


@dataclass
class InsiderTransaction:
    ticker: str
    insider_name: str
    title: str
    transaction_date: date
    shares_traded: int
    shares_held_after: int
    is_sale: bool


@dataclass
class CompanyFinancials:
    ticker: str
    revenue: float
    cash_from_operations: float
    cash_from_financing: float
    business_description: str
    has_real_products: bool


@dataclass
class TradeRecord:
    ticker: str
    timestamp: datetime
    price: float
    size: int
    side: str  # "buy" or "sell"
