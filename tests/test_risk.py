"""Tests for risk monitoring and portfolio controls (Phase 6)."""

from decimal import Decimal

import numpy as np
import pytest

from penny_pipeline.risk.circuit_breakers import (
    CircuitBreaker,
    CircuitBreakerConfig,
    CircuitBreakerState,
)
from penny_pipeline.risk.correlation import CorrelationMonitor, RegimeState
from penny_pipeline.risk.portfolio_controls import (
    CashReserveEnforcer,
    SectorConcentrationLimit,
    VaRCalculator,
)
from penny_pipeline.risk.position_sizer import PositionSizer, kelly_criterion


# ── Position Sizing ──────────────────────────────────────────────────────────


class TestKellyCriterion:
    def test_positive_edge(self):
        f = kelly_criterion(Decimal("0.6"), Decimal("1.5"), Decimal("1.0"))
        assert f > 0

    def test_no_edge_returns_zero(self):
        f = kelly_criterion(Decimal("0.5"), Decimal("1.0"), Decimal("1.0"))
        assert f == Decimal("0")

    def test_negative_edge_clamped_to_zero(self):
        f = kelly_criterion(Decimal("0.3"), Decimal("1.0"), Decimal("1.0"))
        assert f == Decimal("0")

    def test_zero_loss_returns_zero(self):
        f = kelly_criterion(Decimal("0.6"), Decimal("1.0"), Decimal("0"))
        assert f == Decimal("0")


class TestPositionSizer:
    def test_basic_sizing(self):
        sizer = PositionSizer(nav=Decimal("100000"))
        result = sizer.calculate("TEST", Decimal("2.50"), Decimal("0.6"), Decimal("1.5"), Decimal("1.0"))
        assert result.shares > 0
        assert result.position_pct_of_nav <= Decimal("0.02")

    def test_max_position_cap(self):
        sizer = PositionSizer(nav=Decimal("100000"))
        result = sizer.calculate("TEST", Decimal("0.50"), Decimal("0.9"), Decimal("5.0"), Decimal("1.0"))
        assert result.capped
        assert result.position_pct_of_nav <= Decimal("0.02")

    def test_zero_price_rejected(self):
        sizer = PositionSizer(nav=Decimal("100000"))
        result = sizer.calculate("TEST", Decimal("0"), Decimal("0.6"), Decimal("1.5"), Decimal("1.0"))
        assert result.shares == 0
        assert result.rejection_reason is not None

    def test_negative_price_rejected(self):
        sizer = PositionSizer(nav=Decimal("100000"))
        result = sizer.calculate("TEST", Decimal("-1"), Decimal("0.6"), Decimal("1.5"), Decimal("1.0"))
        assert result.shares == 0
        assert result.rejection_reason is not None

    def test_zero_nav_rejected(self):
        sizer = PositionSizer(nav=Decimal("0"))
        result = sizer.calculate("TEST", Decimal("2.50"), Decimal("0.6"), Decimal("1.5"), Decimal("1.0"))
        assert result.shares == 0
        assert result.rejection_reason is not None

    def test_no_edge_zero_shares(self):
        sizer = PositionSizer(nav=Decimal("100000"))
        result = sizer.calculate("TEST", Decimal("2.50"), Decimal("0.3"), Decimal("1.0"), Decimal("1.0"))
        assert result.shares == 0

    def test_custom_kelly_fraction(self):
        sizer_quarter = PositionSizer(nav=Decimal("100000"), kelly_fraction=Decimal("0.25"))
        sizer_half = PositionSizer(nav=Decimal("100000"), kelly_fraction=Decimal("0.50"))
        r1 = sizer_quarter.calculate("TEST", Decimal("2.50"), Decimal("0.6"), Decimal("1.5"), Decimal("1.0"))
        r2 = sizer_half.calculate("TEST", Decimal("2.50"), Decimal("0.6"), Decimal("1.5"), Decimal("1.0"))
        assert r2.kelly_fractional >= r1.kelly_fractional

    def test_two_pct_max_enforced(self):
        sizer = PositionSizer(nav=Decimal("1000000"))
        result = sizer.calculate("TEST", Decimal("1.00"), Decimal("0.8"), Decimal("3.0"), Decimal("1.0"))
        assert result.position_value <= Decimal("20000")


# ── Circuit Breakers ─────────────────────────────────────────────────────────


class TestCircuitBreakers:
    def test_no_trip_within_limits(self):
        cb = CircuitBreaker()
        event = cb.check_portfolio_drawdown(Decimal("100000"), Decimal("90000"))
        assert event is None
        assert cb.state == CircuitBreakerState.ACTIVE

    def test_portfolio_drawdown_trips(self):
        cb = CircuitBreaker()
        event = cb.check_portfolio_drawdown(Decimal("100000"), Decimal("84000"))
        assert event is not None
        assert event.breaker_type == "portfolio"
        assert cb.is_tripped

    def test_portfolio_drawdown_at_boundary(self):
        cb = CircuitBreaker()
        event = cb.check_portfolio_drawdown(Decimal("100000"), Decimal("85000"))
        assert event is not None
        assert cb.is_tripped

    def test_daily_drawdown_trips(self):
        cb = CircuitBreaker()
        event = cb.check_daily_drawdown(Decimal("100000"), Decimal("96500"))
        assert event is not None
        assert event.breaker_type == "daily"
        assert cb.is_tripped

    def test_daily_drawdown_within_limit(self):
        cb = CircuitBreaker()
        event = cb.check_daily_drawdown(Decimal("100000"), Decimal("97500"))
        assert event is None
        assert not cb.is_tripped

    def test_weekly_drawdown_trips(self):
        cb = CircuitBreaker()
        event = cb.check_weekly_drawdown(Decimal("100000"), Decimal("94000"))
        assert event is not None
        assert event.breaker_type == "weekly"

    def test_weekly_drawdown_within_limit(self):
        cb = CircuitBreaker()
        event = cb.check_weekly_drawdown(Decimal("100000"), Decimal("96000"))
        assert event is None

    def test_check_all_multiple_trips(self):
        cb = CircuitBreaker()
        events = cb.check_all(
            peak_nav=Decimal("100000"),
            day_start_nav=Decimal("90000"),
            week_start_nav=Decimal("92000"),
            current_nav=Decimal("84000"),
        )
        assert len(events) >= 1
        types = {e.breaker_type for e in events}
        assert "portfolio" in types

    def test_reset(self):
        cb = CircuitBreaker()
        cb.check_portfolio_drawdown(Decimal("100000"), Decimal("80000"))
        assert cb.is_tripped
        cb.reset()
        assert not cb.is_tripped
        assert cb.state == CircuitBreakerState.ACTIVE

    def test_custom_limits(self):
        config = CircuitBreakerConfig(
            portfolio_drawdown_limit=Decimal("-0.10"),
            daily_drawdown_limit=Decimal("-0.02"),
            weekly_drawdown_limit=Decimal("-0.04"),
        )
        cb = CircuitBreaker(config=config)
        event = cb.check_portfolio_drawdown(Decimal("100000"), Decimal("89000"))
        assert event is not None

    def test_zero_peak_nav_no_trip(self):
        cb = CircuitBreaker()
        event = cb.check_portfolio_drawdown(Decimal("0"), Decimal("100"))
        assert event is None

    def test_trip_events_accumulated(self):
        cb = CircuitBreaker()
        cb.check_portfolio_drawdown(Decimal("100000"), Decimal("80000"))
        cb.check_daily_drawdown(Decimal("90000"), Decimal("86000"))
        assert len(cb.trip_events) == 2


# ── Correlation Monitoring ───────────────────────────────────────────────────


class TestCorrelationMonitor:
    def test_normal_regime(self):
        monitor = CorrelationMonitor()
        np.random.seed(42)
        returns = {
            "A": np.random.normal(0, 0.02, 100).tolist(),
            "B": np.random.normal(0, 0.02, 100).tolist(),
            "C": np.random.normal(0, 0.02, 100).tolist(),
        }
        update = monitor.update(returns)
        assert update.regime == RegimeState.NORMAL
        assert update.avg_pairwise < 0.5
        assert monitor.position_reduction_factor() == 1.0

    def test_high_correlation_regime(self):
        monitor = CorrelationMonitor()
        base = list(range(100))
        returns = {
            "A": [float(x) for x in base],
            "B": [float(x + 0.1) for x in base],
            "C": [float(x + 0.2) for x in base],
        }
        update = monitor.update(returns)
        assert update.regime == RegimeState.HIGH_CORRELATION
        assert update.avg_pairwise > 0.5
        assert monitor.position_reduction_factor() == 0.5

    def test_single_ticker(self):
        monitor = CorrelationMonitor()
        update = monitor.update({"A": [0.01, -0.02, 0.03]})
        assert update.avg_pairwise == 0.0
        assert update.regime == RegimeState.NORMAL

    def test_empty_returns(self):
        monitor = CorrelationMonitor()
        update = monitor.update({})
        assert update.avg_pairwise == 0.0

    def test_history_accumulated(self):
        monitor = CorrelationMonitor()
        np.random.seed(42)
        for _ in range(3):
            monitor.update({"A": np.random.normal(0, 0.02, 50).tolist(), "B": np.random.normal(0, 0.02, 50).tolist()})
        assert len(monitor.history) == 3

    def test_regime_shift_detection(self):
        monitor = CorrelationMonitor()
        np.random.seed(42)
        monitor.update({"A": np.random.normal(0, 0.02, 100).tolist(), "B": np.random.normal(0, 0.02, 100).tolist()})
        assert monitor.regime == RegimeState.NORMAL

        base = list(range(100))
        monitor.update({"A": [float(x) for x in base], "B": [float(x + 0.01) for x in base]})
        assert monitor.regime == RegimeState.HIGH_CORRELATION


# ── Sector Concentration ─────────────────────────────────────────────────────


class TestSectorConcentration:
    def test_within_limits(self):
        limit = SectorConcentrationLimit()
        positions = {"A": Decimal("5000"), "B": Decimal("5000")}
        sectors = {"A": "Technology", "B": "Healthcare"}
        exposures = limit.check(positions, sectors, Decimal("100000"))
        assert all(not e.over_limit for e in exposures)

    def test_over_limit(self):
        limit = SectorConcentrationLimit()
        positions = {"A": Decimal("10000"), "B": Decimal("8000")}
        sectors = {"A": "Technology", "B": "Technology"}
        exposures = limit.check(positions, sectors, Decimal("100000"))
        tech = [e for e in exposures if e.sector == "Technology"][0]
        assert tech.over_limit
        assert tech.excess > 0

    def test_at_limit(self):
        limit = SectorConcentrationLimit()
        positions = {"A": Decimal("15000")}
        sectors = {"A": "Technology"}
        exposures = limit.check(positions, sectors, Decimal("100000"))
        assert not exposures[0].over_limit

    def test_zero_nav(self):
        limit = SectorConcentrationLimit()
        exposures = limit.check({"A": Decimal("100")}, {"A": "Tech"}, Decimal("0"))
        assert exposures == []

    def test_max_additional(self):
        limit = SectorConcentrationLimit()
        positions = {"A": Decimal("10000")}
        sectors = {"A": "Technology"}
        remaining = limit.max_additional_for_sector("Technology", positions, sectors, Decimal("100000"))
        assert remaining == Decimal("5000")

    def test_max_additional_at_limit(self):
        limit = SectorConcentrationLimit()
        positions = {"A": Decimal("15000")}
        sectors = {"A": "Technology"}
        remaining = limit.max_additional_for_sector("Technology", positions, sectors, Decimal("100000"))
        assert remaining == Decimal("0")

    def test_max_additional_over_limit(self):
        limit = SectorConcentrationLimit()
        positions = {"A": Decimal("20000")}
        sectors = {"A": "Technology"}
        remaining = limit.max_additional_for_sector("Technology", positions, sectors, Decimal("100000"))
        assert remaining == Decimal("0")

    def test_unknown_sector(self):
        limit = SectorConcentrationLimit()
        positions = {"A": Decimal("5000")}
        sectors = {}
        exposures = limit.check(positions, sectors, Decimal("100000"))
        assert exposures[0].sector == "Unknown"


# ── Cash Reserve ─────────────────────────────────────────────────────────────


class TestCashReserve:
    def test_compliant(self):
        enforcer = CashReserveEnforcer()
        compliant, pct = enforcer.check(Decimal("100000"), Decimal("25000"))
        assert compliant
        assert pct == Decimal("0.25")

    def test_at_minimum(self):
        enforcer = CashReserveEnforcer()
        compliant, pct = enforcer.check(Decimal("100000"), Decimal("20000"))
        assert compliant

    def test_below_minimum(self):
        enforcer = CashReserveEnforcer()
        compliant, pct = enforcer.check(Decimal("100000"), Decimal("15000"))
        assert not compliant

    def test_available_for_trading(self):
        enforcer = CashReserveEnforcer()
        available = enforcer.available_for_trading(Decimal("100000"), Decimal("30000"))
        assert available == Decimal("10000")

    def test_available_when_at_minimum(self):
        enforcer = CashReserveEnforcer()
        available = enforcer.available_for_trading(Decimal("100000"), Decimal("20000"))
        assert available == Decimal("0")

    def test_available_when_below_minimum(self):
        enforcer = CashReserveEnforcer()
        available = enforcer.available_for_trading(Decimal("100000"), Decimal("10000"))
        assert available == Decimal("0")

    def test_zero_nav(self):
        enforcer = CashReserveEnforcer()
        compliant, _ = enforcer.check(Decimal("0"), Decimal("1000"))
        assert compliant


# ── VaR / CVaR ───────────────────────────────────────────────────────────────


class TestVaR:
    def test_var_95(self):
        calc = VaRCalculator()
        np.random.seed(42)
        returns = np.random.normal(-0.001, 0.02, 1000).tolist()
        result = calc.value_at_risk(returns, confidence=0.95)
        assert result.var < 0
        assert result.confidence == 0.95
        assert result.n_observations == 1000

    def test_var_99(self):
        calc = VaRCalculator()
        np.random.seed(42)
        returns = np.random.normal(-0.001, 0.02, 1000).tolist()
        r95 = calc.value_at_risk(returns, confidence=0.95)
        r99 = calc.value_at_risk(returns, confidence=0.99)
        assert r99.var < r95.var

    def test_cvar_worse_than_var(self):
        calc = VaRCalculator()
        np.random.seed(42)
        returns = np.random.normal(-0.001, 0.02, 1000).tolist()
        result = calc.conditional_var(returns, confidence=0.95)
        assert result.cvar <= result.var
        assert result.n_tail > 0

    def test_insufficient_data(self):
        calc = VaRCalculator()
        result = calc.value_at_risk([0.01])
        assert result.var == 0.0

    def test_cvar_insufficient_data(self):
        calc = VaRCalculator()
        result = calc.conditional_var([])
        assert result.cvar == 0.0
        assert result.n_tail == 0

    def test_empirical_not_normal(self):
        calc = VaRCalculator()
        returns = [-0.10, -0.08, -0.05, -0.02, 0.01, 0.02, 0.03, 0.04, 0.05, 0.06,
                   0.01, 0.02, 0.01, 0.03, 0.02, 0.01, 0.02, 0.01, 0.03, 0.02]
        result = calc.value_at_risk(returns, confidence=0.95)
        assert result.var < -0.05
