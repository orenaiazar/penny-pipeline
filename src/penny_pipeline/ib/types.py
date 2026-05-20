"""Typed data structures for IB API responses."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime


@dataclass
class IBQuote:
    ticker: str
    bid: float
    ask: float
    last: float
    volume: int
    open: float
    high: float
    low: float
    close: float  # prior close
    timestamp: datetime = field(default_factory=datetime.utcnow)


@dataclass
class IBBar:
    ticker: str
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: int
    average: float  # VWAP
    bar_count: int


@dataclass
class IBTicker:
    ticker: str
    conid: int
    exchange: str
    currency: str
    sec_type: str  # STK, OPT, FUT, etc.


@dataclass
class IBOptionContract:
    ticker: str
    expiry: date
    strike: float
    right: str  # "C" or "P"
    exchange: str
    currency: str
    conid: int
    multiplier: float = 100.0
    bid: float = 0.0
    ask: float = 0.0
    last: float = 0.0
    volume: int = 0
    open_interest: int = 0
    implied_vol: float = 0.0
    delta: float = 0.0
    gamma: float = 0.0
    theta: float = 0.0
    vega: float = 0.0


@dataclass
class IBOptionChain:
    ticker: str
    expiries: list[date]
    strikes: list[float]
    contracts: list[IBOptionContract]
