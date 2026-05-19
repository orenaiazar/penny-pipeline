"""Tests for universe filtering engine."""

from decimal import Decimal

import pytest

from penny_pipeline.db.models import Exchange, UniverseStatus
from penny_pipeline.universe.filters import (
    StockCandidate,
    apply_filters,
    check_exchange,
    check_exclusions,
    check_market_cap,
    check_price,
    check_spread,
    check_volume,
    filter_candidates,
)


def _make_candidate(**overrides) -> StockCandidate:
    defaults = {
        "ticker": "TEST",
        "company_name": "Test Corp",
        "exchange": Exchange.NYSE,
        "last_price": Decimal("2.50"),
        "market_cap": Decimal("100_000_000"),
        "avg_daily_volume": 100_000,
        "sec_filing_count": 4,
    }
    defaults.update(overrides)
    return StockCandidate(**defaults)


class TestPriceFilter:
    def test_price_in_range(self):
        assert check_price(_make_candidate(last_price=Decimal("2.50"))).passed

    def test_price_at_lower_bound(self):
        assert check_price(_make_candidate(last_price=Decimal("0.50"))).passed

    def test_price_at_upper_bound(self):
        assert check_price(_make_candidate(last_price=Decimal("5.00"))).passed

    def test_price_below_min(self):
        result = check_price(_make_candidate(last_price=Decimal("0.49")))
        assert not result.passed
        assert "below" in result.reason

    def test_price_above_max(self):
        result = check_price(_make_candidate(last_price=Decimal("5.01")))
        assert not result.passed
        assert "above" in result.reason

    def test_no_price_data(self):
        result = check_price(_make_candidate(last_price=None))
        assert not result.passed
        assert "no price" in result.reason


class TestMarketCapFilter:
    def test_cap_in_range(self):
        assert check_market_cap(_make_candidate(market_cap=Decimal("50_000_000"))).passed

    def test_cap_at_lower_bound(self):
        assert check_market_cap(_make_candidate(market_cap=Decimal("10_000_000"))).passed

    def test_cap_at_upper_bound(self):
        assert check_market_cap(_make_candidate(market_cap=Decimal("300_000_000"))).passed

    def test_cap_below_min(self):
        result = check_market_cap(_make_candidate(market_cap=Decimal("9_999_999")))
        assert not result.passed

    def test_cap_above_max(self):
        result = check_market_cap(_make_candidate(market_cap=Decimal("300_000_001")))
        assert not result.passed

    def test_no_cap_data(self):
        result = check_market_cap(_make_candidate(market_cap=None))
        assert not result.passed


class TestVolumeFilter:
    def test_volume_above_min(self):
        assert check_volume(_make_candidate(avg_daily_volume=100_000)).passed

    def test_volume_at_min(self):
        assert check_volume(_make_candidate(avg_daily_volume=50_000)).passed

    def test_volume_below_min(self):
        result = check_volume(_make_candidate(avg_daily_volume=49_999))
        assert not result.passed

    def test_no_volume_data(self):
        result = check_volume(_make_candidate(avg_daily_volume=None))
        assert not result.passed


class TestExchangeFilter:
    @pytest.mark.parametrize("exchange", [Exchange.NYSE, Exchange.NASDAQ, Exchange.NYSE_AMERICAN])
    def test_allowed_exchanges(self, exchange):
        assert check_exchange(_make_candidate(exchange=exchange)).passed

    def test_otc_excluded(self):
        result = check_exchange(_make_candidate(exchange=Exchange.OTC))
        assert not result.passed
        assert "OTC" in result.reason


class TestExclusionFilter:
    def test_clean_stock_passes(self):
        assert check_exclusions(_make_candidate()).passed

    def test_sec_suspension(self):
        result = check_exclusions(_make_candidate(has_sec_suspension=True))
        assert not result.passed
        assert "suspension" in result.reason.lower()

    def test_going_concern(self):
        result = check_exclusions(_make_candidate(has_going_concern=True))
        assert not result.passed
        assert "going concern" in result.reason.lower()

    def test_reverse_merger(self):
        result = check_exclusions(_make_candidate(is_recent_reverse_merger=True))
        assert not result.passed

    def test_no_revenue_no_runway(self):
        result = check_exclusions(_make_candidate(has_no_revenue_no_runway=True))
        assert not result.passed

    def test_shell_or_spac(self):
        result = check_exclusions(_make_candidate(is_shell_or_spac=True))
        assert not result.passed


class TestSpreadFilter:
    def test_no_spread_data_passes(self):
        assert check_spread(_make_candidate(bid_ask_spread_pct=None)).passed

    def test_spread_within_limit(self):
        assert check_spread(_make_candidate(bid_ask_spread_pct=Decimal("5.0"))).passed

    def test_spread_at_limit(self):
        assert check_spread(_make_candidate(bid_ask_spread_pct=Decimal("10.0"))).passed

    def test_spread_exceeds_limit(self):
        result = check_spread(_make_candidate(bid_ask_spread_pct=Decimal("10.01")))
        assert not result.passed
        assert "spread" in result.reason.lower()


class TestApplyFilters:
    def test_good_stock_passes_all(self):
        candidate = _make_candidate()
        status, reason = apply_filters(candidate)
        assert status == UniverseStatus.ACTIVE
        assert reason is None

    def test_first_failing_filter_determines_exclusion(self):
        candidate = _make_candidate(last_price=Decimal("0.01"), avg_daily_volume=1)
        status, reason = apply_filters(candidate)
        assert status == UniverseStatus.EXCLUDED
        assert "price" in reason.lower()


class TestFilterCandidates:
    def test_filters_batch(self):
        candidates = [
            _make_candidate(ticker="GOOD"),
            _make_candidate(ticker="BAD", last_price=Decimal("0.01")),
            _make_candidate(ticker="ALSO_GOOD", last_price=Decimal("3.00")),
        ]
        passed, rejected = filter_candidates(candidates)
        assert len(passed) == 2
        assert len(rejected) == 1
        assert rejected[0][0].ticker == "BAD"

    def test_all_pass(self):
        candidates = [_make_candidate(ticker=f"T{i}") for i in range(5)]
        passed, rejected = filter_candidates(candidates)
        assert len(passed) == 5
        assert len(rejected) == 0

    def test_all_fail(self):
        candidates = [_make_candidate(ticker=f"T{i}", exchange=Exchange.OTC) for i in range(3)]
        passed, rejected = filter_candidates(candidates)
        assert len(passed) == 0
        assert len(rejected) == 3

    def test_empty_input(self):
        passed, rejected = filter_candidates([])
        assert len(passed) == 0
        assert len(rejected) == 0
