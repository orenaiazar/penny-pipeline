"""Tests for the Red Flag and Fraud Detection Engine with synthetic data."""

from datetime import date, datetime, timedelta

import pytest

from penny_pipeline.red_flags.detectors import (
    InsiderSellingDetector,
    PromotionalCampaignDetector,
    PumpAndDumpDetector,
    ShellCompanyFilter,
    WashTradingDetector,
)
from penny_pipeline.red_flags.engine import RedFlagEngine, ScanInput
from penny_pipeline.red_flags.review_queue import ReviewQueue
from penny_pipeline.red_flags.types import (
    CompanyFinancials,
    FlagType,
    InsiderTransaction,
    PriceBar,
    RedFlagResult,
    Severity,
    TradeRecord,
)


# ── Helpers ──────────────────────────────────────────────────────────

def make_price_bars(
    start_date: date,
    days: int,
    base_price: float = 1.0,
    base_volume: int = 10_000,
    price_multiplier: float = 1.0,
    volume_multiplier: float = 1.0,
    spike_start: int | None = None,
    spike_price_mult: float = 1.0,
    spike_vol_mult: float = 1.0,
) -> list[PriceBar]:
    bars = []
    for i in range(days):
        p = base_price * price_multiplier
        v = int(base_volume * volume_multiplier)

        if spike_start is not None and i >= spike_start:
            p = base_price * spike_price_mult
            v = int(base_volume * spike_vol_mult)

        bars.append(
            PriceBar(
                date=start_date + timedelta(days=i),
                open=p * 0.99,
                high=p * 1.02,
                low=p * 0.98,
                close=p,
                volume=v,
            )
        )
    return bars


def make_insider_sales(
    ticker: str,
    insiders: list[tuple[str, str, int, int]],
    base_date: date | None = None,
) -> list[InsiderTransaction]:
    if base_date is None:
        base_date = date.today()
    txns = []
    for i, (name, title, sold, held_after) in enumerate(insiders):
        txns.append(
            InsiderTransaction(
                ticker=ticker,
                insider_name=name,
                title=title,
                transaction_date=base_date - timedelta(days=i),
                shares_traded=sold,
                shares_held_after=held_after,
                is_sale=True,
            )
        )
    return txns


def make_wash_trades(
    ticker: str,
    count: int,
    size: int = 100,
    interval_seconds: int = 60,
    base_time: datetime | None = None,
) -> list[TradeRecord]:
    if base_time is None:
        base_time = datetime(2026, 1, 15, 10, 0, 0)
    trades = []
    for i in range(count):
        trades.append(
            TradeRecord(
                ticker=ticker,
                timestamp=base_time + timedelta(seconds=i * interval_seconds),
                price=1.50,
                size=size,
                side="buy" if i % 2 == 0 else "sell",
            )
        )
    return trades


# ── Pump-and-Dump Detector ──────────────────────────────────────────

class TestPumpAndDumpDetector:
    def test_flags_classic_pump_pattern(self):
        detector = PumpAndDumpDetector()
        # spike_start=21: bar 20 stays at base price, bars 21-24 spike — gives >50% change
        bars = make_price_bars(
            date(2026, 1, 1), days=25, base_price=1.0, base_volume=10_000,
            spike_start=21, spike_price_mult=2.0, spike_vol_mult=8.0,
        )
        result = detector.detect("PUMP", bars)
        assert result is not None
        assert result.flag_type == FlagType.PUMP_AND_DUMP
        assert result.severity in (Severity.HIGH, Severity.CRITICAL)

    def test_flags_critical_with_social_spike(self):
        detector = PumpAndDumpDetector()
        bars = make_price_bars(
            date(2026, 1, 1), days=25, base_price=1.0, base_volume=10_000,
            spike_start=21, spike_price_mult=2.0, spike_vol_mult=8.0,
        )
        result = detector.detect(
            "PUMP", bars, social_mention_count=400, social_avg_mentions=10.0,
        )
        assert result is not None
        assert result.severity == Severity.CRITICAL
        assert result.auto_exclude is True

    def test_no_flag_normal_trading(self):
        detector = PumpAndDumpDetector()
        bars = make_price_bars(
            date(2026, 1, 1), days=25, base_price=1.0, base_volume=10_000,
        )
        result = detector.detect("SAFE", bars)
        assert result is None

    def test_no_flag_price_up_but_normal_volume(self):
        detector = PumpAndDumpDetector()
        bars = make_price_bars(
            date(2026, 1, 1), days=25, base_price=1.0, base_volume=10_000,
            spike_start=20, spike_price_mult=2.0, spike_vol_mult=1.0,
        )
        result = detector.detect("HALF", bars)
        assert result is None

    def test_insufficient_data(self):
        detector = PumpAndDumpDetector()
        bars = make_price_bars(date(2026, 1, 1), days=3)
        result = detector.detect("SHORT", bars)
        assert result is None


# ── Promotional Campaign Detector ──────────────────────────────────

class TestPromotionalCampaignDetector:
    def test_otc_promo_flag(self):
        detector = PromotionalCampaignDetector()
        result = detector.detect("PRMO", has_otc_promo_flag=True)
        assert result is not None
        assert result.flag_type == FlagType.PROMOTIONAL_CAMPAIGN
        assert result.severity == Severity.HIGH
        assert result.auto_exclude is True

    def test_paid_promo_text(self):
        detector = PromotionalCampaignDetector()
        texts = [
            "This is a paid advertisement. The company compensated us for this article."
        ]
        result = detector.detect("PRMO", promotional_texts=texts)
        assert result is not None
        assert result.flag_type == FlagType.PROMOTIONAL_CAMPAIGN
        assert result.severity == Severity.MEDIUM

    def test_no_flag_clean(self):
        detector = PromotionalCampaignDetector()
        result = detector.detect("CLEAN", promotional_texts=["Great quarterly earnings report."])
        assert result is None

    def test_no_flag_empty(self):
        detector = PromotionalCampaignDetector()
        result = detector.detect("EMPTY")
        assert result is None


# ── Shell Company Filter ────────────────────────────────────────────

class TestShellCompanyFilter:
    def test_flags_shell_company(self):
        sf = ShellCompanyFilter()
        financials = CompanyFinancials(
            ticker="SHEL",
            revenue=50_000,
            cash_from_operations=-10_000,
            cash_from_financing=500_000,
            business_description=(
                "A development stage consulting and advisory company "
                "seeking acquisition opportunities."
            ),
            has_real_products=False,
        )
        result = sf.detect(financials)
        assert result is not None
        assert result.flag_type == FlagType.SHELL_COMPANY
        assert result.auto_exclude is True

    def test_no_flag_real_company(self):
        sf = ShellCompanyFilter()
        financials = CompanyFinancials(
            ticker="REAL",
            revenue=5_000_000,
            cash_from_operations=800_000,
            cash_from_financing=200_000,
            business_description="Manufactures industrial widgets and fasteners.",
            has_real_products=True,
        )
        result = sf.detect(financials)
        assert result is None

    def test_borderline_single_trigger_no_flag(self):
        sf = ShellCompanyFilter()
        financials = CompanyFinancials(
            ticker="BORD",
            revenue=80_000,
            cash_from_operations=50_000,
            cash_from_financing=10_000,
            business_description="Sells software to small businesses.",
            has_real_products=True,
        )
        result = sf.detect(financials)
        assert result is None


# ── Insider Selling Detector ────────────────────────────────────────

class TestInsiderSellingDetector:
    def test_cluster_detected(self):
        detector = InsiderSellingDetector()
        insiders = [
            ("CEO John", "CEO", 5000, 5000),
            ("CFO Jane", "CFO", 8000, 2000),
            ("VP Sales Bob", "VP", 3000, 7000),
        ]
        txns = make_insider_sales("SELL", insiders)
        result = detector.detect("SELL", txns)
        assert result is not None
        assert result.flag_type == FlagType.INSIDER_SELLING_CLUSTER
        assert result.auto_exclude is False

    def test_no_cluster_insufficient_sellers(self):
        detector = InsiderSellingDetector()
        insiders = [
            ("CEO John", "CEO", 5000, 5000),
            ("CFO Jane", "CFO", 100, 9900),  # < 10% threshold
        ]
        txns = make_insider_sales("FEW", insiders)
        result = detector.detect("FEW", txns)
        assert result is None

    def test_no_cluster_old_transactions(self):
        detector = InsiderSellingDetector()
        insiders = [
            ("CEO John", "CEO", 5000, 5000),
            ("CFO Jane", "CFO", 8000, 2000),
            ("VP Bob", "VP", 3000, 7000),
        ]
        txns = make_insider_sales("OLD", insiders, base_date=date(2025, 1, 1))
        result = detector.detect("OLD", txns)
        assert result is None

    def test_empty_transactions(self):
        detector = InsiderSellingDetector()
        result = detector.detect("NONE", [])
        assert result is None


# ── Wash Trading Detector ───────────────────────────────────────────

class TestWashTradingDetector:
    def test_flags_wash_pattern(self):
        detector = WashTradingDetector()
        trades = make_wash_trades("WASH", count=20, size=100, interval_seconds=60)
        result = detector.detect("WASH", trades)
        assert result is not None
        assert result.flag_type == FlagType.WASH_TRADING

    def test_no_flag_varied_trading(self):
        detector = WashTradingDetector()
        base = datetime(2026, 1, 15, 10, 0, 0)
        trades = []
        import random
        rng = random.Random(42)
        for i in range(20):
            trades.append(
                TradeRecord(
                    ticker="NORM",
                    timestamp=base + timedelta(seconds=rng.randint(1, 10000)),
                    price=rng.uniform(1.0, 3.0),
                    size=rng.choice([50, 73, 150, 220, 431, 89, 1234]),
                    side=rng.choice(["buy", "sell"]),
                )
            )
        result = detector.detect("NORM", trades)
        assert result is None

    def test_insufficient_trades(self):
        detector = WashTradingDetector()
        trades = make_wash_trades("FEW", count=3)
        result = detector.detect("FEW", trades)
        assert result is None


# ── Review Queue ────────────────────────────────────────────────────

class TestReviewQueue:
    def _make_flag(self, ticker: str = "TEST") -> RedFlagResult:
        return RedFlagResult(
            ticker=ticker,
            flag_type=FlagType.PUMP_AND_DUMP,
            severity=Severity.HIGH,
            description="test flag",
            evidence="test evidence",
            auto_exclude=False,
        )

    def test_enqueue_and_pending(self):
        q = ReviewQueue()
        q.enqueue(self._make_flag())
        q.enqueue(self._make_flag("OTHER"))
        assert len(q.pending()) == 2

    def test_approve(self):
        q = ReviewQueue()
        q.enqueue(self._make_flag())
        item = q.approve(1, notes="Looks fine")
        assert item.status == "APPROVED"
        assert item.reviewer_notes == "Looks fine"
        assert item.reviewed_at is not None
        assert len(q.pending()) == 0

    def test_reject(self):
        q = ReviewQueue()
        q.enqueue(self._make_flag())
        item = q.reject(1, notes="False positive")
        assert item.status == "REJECTED"

    def test_escalate(self):
        q = ReviewQueue()
        q.enqueue(self._make_flag())
        item = q.escalate(1, notes="Need senior review")
        assert item.status == "ESCALATED"

    def test_by_ticker(self):
        q = ReviewQueue()
        q.enqueue(self._make_flag("AAA"))
        q.enqueue(self._make_flag("BBB"))
        q.enqueue(self._make_flag("AAA"))
        assert len(q.by_ticker("AAA")) == 2

    def test_summary(self):
        q = ReviewQueue()
        q.enqueue(self._make_flag())
        q.enqueue(self._make_flag())
        q.enqueue(self._make_flag())
        q.approve(1)
        q.reject(2)
        s = q.summary()
        assert s["PENDING"] == 1
        assert s["APPROVED"] == 1
        assert s["REJECTED"] == 1

    def test_not_found_raises(self):
        q = ReviewQueue()
        with pytest.raises(ValueError, match="not found"):
            q.approve(999)


# ── Red Flag Engine (Integration) ──────────────────────────────────

class TestRedFlagEngine:
    def test_scan_detects_pump_and_dump(self):
        engine = RedFlagEngine()
        bars = make_price_bars(
            date(2026, 1, 1), days=25, base_price=1.0, base_volume=10_000,
            spike_start=21, spike_price_mult=2.0, spike_vol_mult=8.0,
        )
        inp = ScanInput(ticker="PUMP", price_history=bars)
        result = engine.scan(inp)
        assert len(result.flags) == 1
        assert result.flags[0].flag_type == FlagType.PUMP_AND_DUMP
        assert len(engine.review_queue.pending()) == 1

    def test_scan_auto_excludes_shell_company(self):
        engine = RedFlagEngine()
        financials = CompanyFinancials(
            ticker="SHEL",
            revenue=50_000,
            cash_from_operations=-10_000,
            cash_from_financing=500_000,
            business_description="Development stage consulting seeking acquisition.",
            has_real_products=False,
        )
        inp = ScanInput(ticker="SHEL", financials=financials)
        result = engine.scan(inp)
        assert result.auto_excluded is True
        assert len(result.exclusion_reasons) > 0

    def test_scan_clean_stock(self):
        engine = RedFlagEngine()
        bars = make_price_bars(date(2026, 1, 1), days=25)
        inp = ScanInput(ticker="SAFE", price_history=bars)
        result = engine.scan(inp)
        assert len(result.flags) == 0
        assert result.auto_excluded is False

    def test_scan_multiple_flags(self):
        engine = RedFlagEngine()
        bars = make_price_bars(
            date(2026, 1, 1), days=25, base_price=1.0, base_volume=10_000,
            spike_start=20, spike_price_mult=2.0, spike_vol_mult=8.0,
        )
        wash_trades = make_wash_trades("MULTI", count=20, size=100, interval_seconds=60)
        inp = ScanInput(
            ticker="MULTI",
            price_history=bars,
            has_otc_promo_flag=True,
            trades=wash_trades,
        )
        result = engine.scan(inp)
        assert len(result.flags) >= 2
        assert result.auto_excluded is True

    def test_scan_universe(self):
        engine = RedFlagEngine()
        inputs = [
            ScanInput(
                ticker="PUMP",
                price_history=make_price_bars(
                    date(2026, 1, 1), 25, spike_start=21,
                    spike_price_mult=2.0, spike_vol_mult=8.0,
                ),
            ),
            ScanInput(
                ticker="SAFE",
                price_history=make_price_bars(date(2026, 1, 1), 25),
            ),
            ScanInput(
                ticker="SHEL",
                financials=CompanyFinancials(
                    ticker="SHEL",
                    revenue=20_000,
                    cash_from_operations=-5_000,
                    cash_from_financing=400_000,
                    business_description="Blank check consulting advisory holdings.",
                    has_real_products=False,
                ),
            ),
        ]
        results = engine.scan_universe(inputs)
        assert len(results) == 3
        excluded = [r for r in results if r.auto_excluded]
        flagged = [r for r in results if r.flags and not r.auto_excluded]
        clean = [r for r in results if not r.flags]
        assert len(excluded) >= 1
        assert len(clean) >= 1
        assert len(engine.review_queue.all_items()) >= 2

    def test_review_queue_populated_on_scan(self):
        engine = RedFlagEngine()
        inp = ScanInput(ticker="PRMO", has_otc_promo_flag=True)
        engine.scan(inp)
        assert len(engine.review_queue.all_items()) == 1
        item = engine.review_queue.all_items()[0]
        assert item.ticker == "PRMO"
        assert item.flag_type == FlagType.PROMOTIONAL_CAMPAIGN
