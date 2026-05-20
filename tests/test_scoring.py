"""Tests for the 4-pillar scoring engine."""

from datetime import datetime, timezone

import numpy as np
import pytest

from penny_pipeline.db.models import ConfidenceTier
from penny_pipeline.scoring.catalyst import (
    CatalystData,
    _score_business_events,
    _score_earnings,
    _score_insider_activity,
    _score_regulatory,
    _score_volume_catalyst,
    score_catalyst,
)
from penny_pipeline.scoring.composite import (
    ScoringWeights,
    assign_tier,
    compute_composite,
)
from penny_pipeline.scoring.engine import score_ticker
from penny_pipeline.scoring.fundamental import (
    FundamentalData,
    _score_cash_burn,
    _score_leverage,
    _score_revenue_growth,
    score_fundamental,
)
from penny_pipeline.scoring.risk import (
    RiskData,
    _score_auditor,
    _score_dilution,
    _score_promotion,
    _score_related_party,
    _score_sec_regulatory,
    score_risk,
)
from penny_pipeline.scoring.technical import (
    _compute_rsi,
    _score_bollinger,
    _score_dma_crossover,
    _score_macd,
    _score_rsi,
    _score_volume_trend,
    score_technical,
)


# ---------------------------------------------------------------------------
# Pillar 1: Fundamental
# ---------------------------------------------------------------------------


class TestRevenueGrowthScore:
    def test_high_growth_scores_100(self):
        assert _score_revenue_growth(60) == 100.0

    def test_at_50pct_scores_100(self):
        assert _score_revenue_growth(50) == 100.0

    def test_25pct_growth_scores_70(self):
        assert _score_revenue_growth(25) == 70.0

    def test_zero_growth_in_range(self):
        s = _score_revenue_growth(0)
        assert 30.0 <= s <= 31.0

    def test_negative_growth_penalized(self):
        assert _score_revenue_growth(-20) < 15.0

    def test_score_bounded_zero(self):
        assert _score_revenue_growth(-1000) >= 0.0


class TestCashBurnScore:
    def test_24_months_scores_100(self):
        assert _score_cash_burn(24) == 100.0

    def test_36_months_scores_100(self):
        assert _score_cash_burn(36) == 100.0

    def test_12_months_scores_70(self):
        assert _score_cash_burn(12) == 70.0

    def test_3_months_is_low(self):
        assert _score_cash_burn(3) < 20.0

    def test_zero_months_near_zero(self):
        assert _score_cash_burn(0) == 0.0


class TestLeverageScore:
    def test_low_debt_scores_100(self):
        assert _score_leverage(0.0) == 100.0
        assert _score_leverage(0.3) == 100.0

    def test_moderate_debt_penalized(self):
        assert _score_leverage(1.0) < 50.0

    def test_high_debt_scores_low(self):
        assert _score_leverage(2.5) == 0.0

    def test_score_bounded(self):
        assert _score_leverage(100) == 0.0


class TestFundamentalScorer:
    def test_all_none_returns_zero(self):
        score, bd = score_fundamental(FundamentalData())
        assert score == 0.0

    def test_excellent_fundamentals_score_high(self):
        data = FundamentalData(
            revenue_growth_pct=40.0,
            gross_margin_pct=55.0,
            operating_margin_pct=15.0,
            cash_burn_months=24.0,
            debt_to_equity=0.2,
            insider_ownership_pct=20.0,
            institutional_ownership_pct=40.0,
        )
        score, bd = score_fundamental(data)
        assert score >= 80.0

    def test_partial_data_uses_available(self):
        data = FundamentalData(revenue_growth_pct=25.0)
        score, bd = score_fundamental(data)
        assert score > 0
        assert bd.revenue_growth is not None
        assert bd.margins is None

    def test_score_bounded_0_100(self):
        data = FundamentalData(
            revenue_growth_pct=1000.0,
            gross_margin_pct=100.0,
            cash_burn_months=100.0,
        )
        score, _ = score_fundamental(data)
        assert 0.0 <= score <= 100.0

    def test_poor_fundamentals_score_low(self):
        data = FundamentalData(
            revenue_growth_pct=-30.0,
            gross_margin_pct=-10.0,
            cash_burn_months=2.0,
            debt_to_equity=3.0,
        )
        score, _ = score_fundamental(data)
        assert score < 30.0


# ---------------------------------------------------------------------------
# Pillar 2: Technical
# ---------------------------------------------------------------------------


def _make_closes(n: int = 60, trend: str = "up") -> np.ndarray:
    base = np.ones(n) * 2.0
    if trend == "up":
        return base + np.arange(n) * 0.02
    if trend == "down":
        return base + np.arange(n, 0, -1) * 0.02
    return base


def _make_volumes(n: int = 60, spike: bool = False) -> np.ndarray:
    vols = np.ones(n, dtype=float) * 100_000
    if spike:
        vols[-5:] = 300_000
    return vols


class TestRSI:
    def test_needs_sufficient_data(self):
        assert _compute_rsi(np.array([1.0, 2.0, 3.0])) is None

    def test_all_gains_returns_100(self):
        closes = np.array([float(i) for i in range(1, 30)])
        rsi = _compute_rsi(closes)
        assert rsi == 100.0

    def test_all_losses_returns_zero(self):
        closes = np.array([float(i) for i in range(29, 0, -1)])
        rsi = _compute_rsi(closes)
        assert rsi == 0.0

    def test_rsi_in_range(self):
        rng = np.random.default_rng(42)
        closes = 2.0 + np.cumsum(rng.standard_normal(50)) * 0.1
        rsi = _compute_rsi(closes)
        assert rsi is not None
        assert 0.0 <= rsi <= 100.0


class TestDMACrossover:
    def test_needs_50_bars(self):
        closes = np.ones(40)
        assert _score_dma_crossover(closes) is None

    def test_uptrend_scores_above_50(self):
        closes = _make_closes(60, "up")
        score = _score_dma_crossover(closes)
        assert score is not None and score > 50.0

    def test_downtrend_scores_below_50(self):
        closes = _make_closes(60, "down")
        score = _score_dma_crossover(closes)
        assert score is not None and score < 60.0


class TestVolumeTrend:
    def test_needs_20_bars(self):
        assert _score_volume_trend(np.ones(10)) is None

    def test_volume_spike_scores_high(self):
        vols = _make_volumes(60, spike=True)
        score = _score_volume_trend(vols)
        assert score is not None and score >= 60.0

    def test_flat_volume_midrange(self):
        vols = _make_volumes(60)
        score = _score_volume_trend(vols)
        assert score is not None and 50.0 <= score <= 80.0


class TestBollingerScore:
    def test_needs_20_bars(self):
        assert _score_bollinger(np.ones(10)) is None

    def test_price_at_lower_band_scores_high(self):
        closes = np.ones(20) * 2.0
        closes[-1] = 1.5
        score = _score_bollinger(closes)
        assert score is not None and score >= 75.0

    def test_price_at_upper_band_scores_low(self):
        closes = np.ones(20) * 2.0
        closes[-1] = 2.5
        score = _score_bollinger(closes)
        assert score is not None and score <= 35.0


class TestMACDScore:
    def test_needs_sufficient_data(self):
        assert _score_macd(np.ones(20)) is None

    def test_returns_float_with_enough_data(self):
        closes = _make_closes(60, "up")
        score = _score_macd(closes)
        assert score is not None
        assert 0.0 <= score <= 100.0


class TestTechnicalScorer:
    def test_empty_arrays_return_zero(self):
        score, _ = score_technical(np.array([]), np.array([]))
        assert score == 0.0

    def test_full_data_produces_score(self):
        closes = _make_closes(60, "up")
        vols = _make_volumes(60)
        score, bd = score_technical(closes, vols)
        assert 0.0 <= score <= 100.0
        assert bd.dma_crossover is not None
        assert bd.rsi is not None
        assert bd.volume_trend is not None

    def test_score_bounded(self):
        closes = np.ones(100) * 3.0
        vols = np.ones(100) * 50_000
        score, _ = score_technical(closes, vols)
        assert 0.0 <= score <= 100.0


# ---------------------------------------------------------------------------
# Pillar 3: Catalyst
# ---------------------------------------------------------------------------


class TestEarningsScore:
    def test_large_positive_surprise_scores_100(self):
        assert _score_earnings(25) == 100.0

    def test_zero_surprise_midrange(self):
        assert _score_earnings(0) == 50.0

    def test_negative_surprise_low(self):
        assert _score_earnings(-10) < 20.0

    def test_bounded(self):
        assert _score_earnings(-100) >= 0.0


class TestRegulatoryScore:
    def test_no_catalyst_scores_base(self):
        assert _score_regulatory(CatalystData()) == 30.0

    def test_fda_catalyst_adds_points(self):
        d = CatalystData(has_fda_catalyst=True)
        assert _score_regulatory(d) == 70.0

    def test_both_catalysts_cap_at_100(self):
        d = CatalystData(has_fda_catalyst=True, has_regulatory_approval=True)
        assert _score_regulatory(d) == 100.0


class TestInsiderActivityScore:
    def test_no_activity_returns_50(self):
        assert _score_insider_activity(CatalystData()) == 50.0

    def test_strong_cluster_scores_high(self):
        d = CatalystData(
            insider_buy_count_90d=3,
            insider_buy_value_90d=150_000,
            insider_sell_count_90d=0,
        )
        assert _score_insider_activity(d) >= 90.0

    def test_heavy_selling_scores_low(self):
        d = CatalystData(insider_buy_count_90d=0, insider_sell_count_90d=5)
        assert _score_insider_activity(d) <= 10.0


class TestCatalystScorer:
    def test_no_data_base_score(self):
        score, _ = score_catalyst(CatalystData())
        assert 0.0 < score < 60.0

    def test_all_catalysts_fires_high(self):
        d = CatalystData(
            earnings_surprise_pct=15.0,
            has_fda_catalyst=True,
            has_contract_win=True,
            insider_buy_count_90d=3,
            insider_buy_value_90d=200_000,
            volume_spike_ratio=3.0,
        )
        score, _ = score_catalyst(d)
        assert score >= 75.0

    def test_score_bounded(self):
        d = CatalystData(
            earnings_surprise_pct=100.0,
            has_fda_catalyst=True,
            has_regulatory_approval=True,
            has_contract_win=True,
            has_partnership_announcement=True,
            insider_buy_count_90d=10,
            insider_buy_value_90d=1_000_000,
            volume_spike_ratio=10.0,
        )
        score, _ = score_catalyst(d)
        assert 0.0 <= score <= 100.0


# ---------------------------------------------------------------------------
# Pillar 4: Risk
# ---------------------------------------------------------------------------


class TestAuditorScore:
    def test_clean_big4_scores_100(self):
        assert _score_auditor(RiskData(auditor_is_big4=True)) == 100.0

    def test_auditor_change_penalized(self):
        assert _score_auditor(RiskData(auditor_changed_12m=True)) == 75.0

    def test_non_big4_penalized(self):
        assert _score_auditor(RiskData(auditor_is_big4=False)) == 85.0

    def test_both_flags_penalized(self):
        d = RiskData(auditor_changed_12m=True, auditor_is_big4=False)
        assert _score_auditor(d) == 60.0


class TestPromotionScore:
    def test_no_promo_scores_100(self):
        assert _score_promotion(RiskData()) == 100.0

    def test_one_promo_flag_penalized(self):
        d = RiskData(has_promo_flags=True, promo_flag_count=1)
        assert _score_promotion(d) == 80.0

    def test_many_promo_flags_near_zero(self):
        d = RiskData(has_promo_flags=True, promo_flag_count=5)
        assert _score_promotion(d) == 0.0


class TestDilutionScore:
    def test_no_dilution_scores_100(self):
        assert _score_dilution(RiskData()) == 100.0

    def test_high_share_growth_penalized(self):
        d = RiskData(outstanding_shares_growth_pct=60.0)
        assert _score_dilution(d) <= 50.0

    def test_high_dilution_risk_penalized(self):
        d = RiskData(dilution_risk_pct=35.0)
        assert _score_dilution(d) <= 75.0


class TestSECRegulatoryScore:
    def test_clean_scores_100(self):
        assert _score_sec_regulatory(RiskData()) == 100.0

    def test_enforcement_action_penalized(self):
        d = RiskData(sec_enforcement_action=True)
        assert _score_sec_regulatory(d) == 50.0

    def test_going_concern_penalized(self):
        d = RiskData(going_concern_risk=True)
        assert _score_sec_regulatory(d) == 70.0

    def test_comment_letters_penalized(self):
        d = RiskData(sec_comment_letters_12m=3)
        assert _score_sec_regulatory(d) == 80.0


class TestRiskScorer:
    def test_clean_stock_scores_100(self):
        score, bd = score_risk(RiskData())
        assert score == 100.0
        assert bd.auditor == 100.0
        assert bd.promotion == 100.0

    def test_all_risk_flags_scores_low(self):
        d = RiskData(
            auditor_changed_12m=True,
            auditor_is_big4=False,
            has_promo_flags=True,
            promo_flag_count=5,
            outstanding_shares_growth_pct=70.0,
            dilution_risk_pct=40.0,
            has_related_party_transactions=True,
            related_party_amount_pct_revenue=25.0,
            sec_enforcement_action=True,
            going_concern_risk=True,
            sec_comment_letters_12m=4,
        )
        score, _ = score_risk(d)
        assert score < 30.0

    def test_score_bounded(self):
        score, _ = score_risk(RiskData())
        assert 0.0 <= score <= 100.0


# ---------------------------------------------------------------------------
# Composite scoring + tier assignment
# ---------------------------------------------------------------------------


class TestAssignTier:
    @pytest.mark.parametrize("score,expected", [
        (100.0, ConfidenceTier.A),
        (75.0, ConfidenceTier.A),
        (74.9, ConfidenceTier.B),
        (55.0, ConfidenceTier.B),
        (54.9, ConfidenceTier.C),
        (35.0, ConfidenceTier.C),
        (34.9, ConfidenceTier.D),
        (0.0, ConfidenceTier.D),
    ])
    def test_tier_thresholds(self, score, expected):
        assert assign_tier(score) == expected


class TestScoringWeights:
    def test_default_weights_sum_to_one(self):
        w = ScoringWeights()
        w.validate()  # should not raise

    def test_invalid_sum_raises(self):
        w = ScoringWeights(fundamental=0.5, technical=0.5, catalyst=0.5, risk=0.5)
        with pytest.raises(ValueError, match="sum to 1.0"):
            w.validate()

    def test_negative_weight_raises(self):
        w = ScoringWeights(fundamental=-0.1, technical=0.35, catalyst=0.35, risk=0.5)
        with pytest.raises(ValueError):
            w.validate()


class TestComputeComposite:
    def test_default_weights(self):
        composite, tier = compute_composite(80, 70, 75, 90)
        expected = 80 * 0.30 + 70 * 0.25 + 75 * 0.25 + 90 * 0.20
        assert abs(composite - expected) < 0.01

    def test_all_zero_scores_tier_d(self):
        composite, tier = compute_composite(0, 0, 0, 0)
        assert composite == 0.0
        assert tier == ConfidenceTier.D

    def test_all_100_scores_tier_a(self):
        composite, tier = compute_composite(100, 100, 100, 100)
        assert composite == 100.0
        assert tier == ConfidenceTier.A

    def test_custom_weights(self):
        w = ScoringWeights(fundamental=0.40, technical=0.30, catalyst=0.20, risk=0.10)
        composite, _ = compute_composite(100, 0, 0, 0, weights=w)
        assert abs(composite - 40.0) < 0.01

    def test_composite_bounded(self):
        composite, _ = compute_composite(100, 100, 100, 100)
        assert 0.0 <= composite <= 100.0


# ---------------------------------------------------------------------------
# Full engine integration
# ---------------------------------------------------------------------------


class TestScoreTicker:
    def _make_closes(self) -> np.ndarray:
        return np.array([2.0 + i * 0.01 for i in range(60)])

    def _make_volumes(self) -> np.ndarray:
        return np.array([100_000 + i * 500 for i in range(60)], dtype=float)

    def test_produces_scoring_result(self):
        result = score_ticker(
            ticker="TEST",
            fundamental_data=FundamentalData(revenue_growth_pct=20.0),
            closes=self._make_closes(),
            volumes=self._make_volumes(),
            catalyst_data=CatalystData(),
            risk_data=RiskData(),
        )
        assert result.ticker == "TEST"
        assert 0.0 <= result.composite_score <= 100.0
        assert result.confidence_tier in list(ConfidenceTier)
        assert result.scored_at is not None

    def test_idempotent_with_fixed_timestamp(self):
        ts = datetime(2025, 1, 15, 12, 0, 0, tzinfo=timezone.utc)
        closes = self._make_closes()
        volumes = self._make_volumes()
        kwargs = dict(
            ticker="IDEM",
            fundamental_data=FundamentalData(revenue_growth_pct=15.0),
            closes=closes,
            volumes=volumes,
            catalyst_data=CatalystData(),
            risk_data=RiskData(),
            scored_at=ts,
        )
        r1 = score_ticker(**kwargs)
        r2 = score_ticker(**kwargs)
        assert r1.composite_score == r2.composite_score
        assert r1.confidence_tier == r2.confidence_tier
        assert r1.scored_at == r2.scored_at

    def test_high_quality_ticker_scores_tier_a_or_b(self):
        result = score_ticker(
            ticker="QUAL",
            fundamental_data=FundamentalData(
                revenue_growth_pct=40.0,
                gross_margin_pct=55.0,
                cash_burn_months=30.0,
                debt_to_equity=0.1,
                insider_ownership_pct=20.0,
                institutional_ownership_pct=35.0,
            ),
            closes=self._make_closes(),
            volumes=self._make_volumes(),
            catalyst_data=CatalystData(
                earnings_surprise_pct=12.0,
                insider_buy_count_90d=3,
                insider_buy_value_90d=100_000,
            ),
            risk_data=RiskData(),
        )
        assert result.confidence_tier in (ConfidenceTier.A, ConfidenceTier.B)

    def test_risky_ticker_penalized(self):
        result = score_ticker(
            ticker="RISKY",
            fundamental_data=FundamentalData(
                revenue_growth_pct=-20.0,
                cash_burn_months=2.0,
                debt_to_equity=3.0,
            ),
            closes=np.array([3.0 - i * 0.02 for i in range(60)]),
            volumes=self._make_volumes(),
            catalyst_data=CatalystData(),
            risk_data=RiskData(
                has_promo_flags=True,
                promo_flag_count=3,
                sec_enforcement_action=True,
                outstanding_shares_growth_pct=60.0,
            ),
        )
        assert result.composite_score < 55.0

    def test_all_pillar_breakdowns_populated(self):
        result = score_ticker(
            ticker="BRK",
            fundamental_data=FundamentalData(
                revenue_growth_pct=10.0,
                gross_margin_pct=30.0,
            ),
            closes=self._make_closes(),
            volumes=self._make_volumes(),
            catalyst_data=CatalystData(earnings_surprise_pct=5.0),
            risk_data=RiskData(),
        )
        assert result.fundamental_breakdown.revenue_growth is not None
        assert result.fundamental_breakdown.margins is not None
        assert result.risk_breakdown.auditor is not None
        assert result.risk_breakdown.promotion is not None
