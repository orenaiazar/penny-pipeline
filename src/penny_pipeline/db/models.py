from datetime import date, datetime
from decimal import Decimal
from enum import Enum as PyEnum

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Exchange(PyEnum):
    NYSE = "NYSE"
    NASDAQ = "NASDAQ"
    NYSE_AMERICAN = "NYSE_AMERICAN"
    OTC = "OTC"


class UniverseStatus(PyEnum):
    ACTIVE = "ACTIVE"
    EXCLUDED = "EXCLUDED"
    WATCHLIST = "WATCHLIST"


class ConfidenceTier(PyEnum):
    A = "A"
    B = "B"
    C = "C"
    D = "D"


class FilingType(PyEnum):
    FORM_10K = "10-K"
    FORM_10Q = "10-Q"
    FORM_8K = "8-K"
    FORM_4 = "4"
    FORM_13F = "13-F"
    FORM_S1 = "S-1"
    FORM_S3 = "S-3"


class AlertSeverity(PyEnum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class RedFlagType(PyEnum):
    PUMP_AND_DUMP = "PUMP_AND_DUMP"
    PROMOTIONAL_CAMPAIGN = "PROMOTIONAL_CAMPAIGN"
    SHELL_COMPANY = "SHELL_COMPANY"
    INSIDER_SELLING_CLUSTER = "INSIDER_SELLING_CLUSTER"
    WASH_TRADING = "WASH_TRADING"


class RedFlagSeverity(PyEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class ReviewStatus(PyEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    ESCALATED = "ESCALATED"


class Stock(Base):
    __tablename__ = "stocks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(10), unique=True, nullable=False, index=True)
    company_name: Mapped[str] = mapped_column(String(255), nullable=False)
    cik: Mapped[str | None] = mapped_column(String(20), index=True)
    exchange: Mapped[Exchange] = mapped_column(Enum(Exchange), nullable=False)
    market_cap: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    last_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    avg_daily_volume: Mapped[int | None] = mapped_column(Integer)
    bid_ask_spread_pct: Mapped[Decimal | None] = mapped_column(Numeric(6, 4))
    status: Mapped[UniverseStatus] = mapped_column(
        Enum(UniverseStatus), nullable=False, default=UniverseStatus.ACTIVE
    )
    exclusion_reason: Mapped[str | None] = mapped_column(Text)
    sec_filing_count: Mapped[int] = mapped_column(Integer, default=0)
    last_updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        Index("ix_stocks_exchange_status", "exchange", "status"),
        Index("ix_stocks_price_cap", "last_price", "market_cap"),
    )


class Score(Base):
    __tablename__ = "scores"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    scored_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    fundamental_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    technical_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    catalyst_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    risk_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    composite_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    confidence_tier: Mapped[ConfidenceTier | None] = mapped_column(Enum(ConfidenceTier))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (Index("ix_scores_ticker_scored_at", "ticker", "scored_at"),)


class SECFiling(Base):
    __tablename__ = "sec_filings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    cik: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    accession_number: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    filing_type: Mapped[FilingType] = mapped_column(Enum(FilingType), nullable=False)
    filing_date: Mapped[date] = mapped_column(Date, nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    filing_url: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    parsed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        Index("ix_filings_ticker_type_date", "ticker", "filing_type", "filing_date"),
    )


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    alert_type: Mapped[str] = mapped_column(String(50), nullable=False)
    severity: Mapped[AlertSeverity] = mapped_column(Enum(AlertSeverity), nullable=False)
    ticker: Mapped[str | None] = mapped_column(String(10), index=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    acknowledged: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        Index("ix_alerts_severity_ack", "severity", "acknowledged"),
    )


class Position(Base):
    __tablename__ = "positions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    avg_entry_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    current_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    unrealized_pnl: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class RedFlag(Base):
    __tablename__ = "red_flags"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    flag_type: Mapped[RedFlagType] = mapped_column(Enum(RedFlagType), nullable=False)
    severity: Mapped[RedFlagSeverity] = mapped_column(Enum(RedFlagSeverity), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[str | None] = mapped_column(Text)
    auto_exclude: Mapped[bool] = mapped_column(Boolean, default=False)
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        Index("ix_red_flags_ticker_type", "ticker", "flag_type"),
        Index("ix_red_flags_severity", "severity"),
        Index("ix_red_flags_detected_at", "detected_at"),
    )


class IBRealtimeQuote(Base):
    """Snapshot quotes sourced from Interactive Brokers."""

    __tablename__ = "ib_realtime_quotes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    bid: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    ask: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    last: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    volume: Mapped[int | None] = mapped_column(Integer)
    open: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    high: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    low: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    prior_close: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        Index("ix_ib_quotes_ticker_captured", "ticker", "captured_at"),
    )


class IBOptionSnapshot(Base):
    """Option contract snapshots sourced from Interactive Brokers."""

    __tablename__ = "ib_option_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    expiry: Mapped[date] = mapped_column(Date, nullable=False)
    strike: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    right: Mapped[str] = mapped_column(String(1), nullable=False)  # C or P
    exchange: Mapped[str] = mapped_column(String(10), nullable=False)
    conid: Mapped[int] = mapped_column(Integer, nullable=False)
    bid: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    ask: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    last: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    volume: Mapped[int | None] = mapped_column(Integer)
    open_interest: Mapped[int | None] = mapped_column(Integer)
    implied_vol: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    delta: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    gamma: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
    theta: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
    vega: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        Index("ix_ib_opts_ticker_expiry_strike", "ticker", "expiry", "strike", "right"),
        Index("ix_ib_opts_captured_at", "captured_at"),
    )


class ReviewQueueItem(Base):
    __tablename__ = "review_queue"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    red_flag_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    ticker: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    flag_type: Mapped[RedFlagType] = mapped_column(Enum(RedFlagType), nullable=False)
    status: Mapped[ReviewStatus] = mapped_column(
        Enum(ReviewStatus), nullable=False, default=ReviewStatus.PENDING
    )
    reviewer_notes: Mapped[str | None] = mapped_column(Text)
    queued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_review_queue_status", "status"),
        Index("ix_review_queue_ticker_status", "ticker", "status"),
    )


class TradingStrategy(PyEnum):
    OPTIONS_PREMIUM = "OPTIONS_PREMIUM"
    TREND_FOLLOWING = "TREND_FOLLOWING"
    MEAN_REVERSION = "MEAN_REVERSION"


class TradeSide(PyEnum):
    BUY = "BUY"
    SELL = "SELL"


class StrategyTrade(Base):
    __tablename__ = "strategy_trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    strategy: Mapped[TradingStrategy] = mapped_column(
        Enum(TradingStrategy), nullable=False, index=True
    )
    ticker: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    side: Mapped[TradeSide] = mapped_column(Enum(TradeSide), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    signal_price: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    fill_price: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    slippage_bps: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    signal_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    realized_pnl: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    commission: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        Index("ix_strategy_trades_strategy_executed", "strategy", "executed_at"),
        Index("ix_strategy_trades_ticker_executed", "ticker", "executed_at"),
    )


class StrategySnapshot(Base):
    __tablename__ = "strategy_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    strategy: Mapped[TradingStrategy] = mapped_column(
        Enum(TradingStrategy), nullable=False, index=True
    )
    snapshot_date: Mapped[date] = mapped_column(Date, nullable=False)
    cumulative_pnl: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=0)
    daily_pnl: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=0)
    sharpe_ratio: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    max_drawdown_pct: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    current_drawdown_pct: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    win_rate: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    trade_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    winning_trades: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    losing_trades: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    avg_win: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    avg_loss: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    target_allocation_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    actual_allocation_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    nav: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        Index(
            "ix_strategy_snapshots_strategy_date",
            "strategy",
            "snapshot_date",
            unique=True,
        ),
    )
