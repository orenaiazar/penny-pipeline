"""Pillar 3: Catalyst Scoring (25% weight).

Scores based on: earnings surprises, FDA/regulatory events, contract wins,
insider buying clusters, and unusual volume spikes.
Designed to capture near-term positive catalysts that could drive price action.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class CatalystData:
    earnings_surprise_pct: float | None = None
    has_fda_catalyst: bool = False
    has_regulatory_approval: bool = False
    has_contract_win: bool = False
    insider_buy_count_90d: int = 0
    insider_buy_value_90d: float = 0.0
    insider_sell_count_90d: int = 0
    volume_spike_ratio: float | None = None
    recent_8k_count_30d: int = 0
    has_partnership_announcement: bool = False


@dataclass
class CatalystBreakdown:
    earnings: float | None = None
    regulatory: float | None = None
    business_events: float | None = None
    insider_activity: float | None = None
    volume_catalyst: float | None = None


def _score_earnings(surprise_pct: float) -> float:
    if surprise_pct >= 20:
        return 100.0
    if surprise_pct >= 10:
        return 80.0 + (surprise_pct - 10) * 2.0
    if surprise_pct >= 5:
        return 65.0 + (surprise_pct - 5) * 3.0
    if surprise_pct >= 0:
        return 50.0 + surprise_pct * 3.0
    if surprise_pct >= -5:
        return 30.0 + (surprise_pct + 5) * 4.0
    if surprise_pct >= -10:
        return 15.0 + (surprise_pct + 10) * 3.0
    return max(0.0, 15.0 + (surprise_pct + 10) * 1.5)


def _score_regulatory(data: CatalystData) -> float:
    score = 30.0
    if data.has_fda_catalyst:
        score += 40.0
    if data.has_regulatory_approval:
        score += 30.0
    return min(100.0, score)


def _score_business_events(data: CatalystData) -> float:
    score = 30.0
    if data.has_contract_win:
        score += 35.0
    if data.has_partnership_announcement:
        score += 25.0
    if data.recent_8k_count_30d >= 3:
        score += 15.0
    elif data.recent_8k_count_30d >= 1:
        score += 8.0
    return min(100.0, score)


def _score_insider_activity(data: CatalystData) -> float:
    buys = data.insider_buy_count_90d
    sells = data.insider_sell_count_90d
    buy_value = data.insider_buy_value_90d

    if buys == 0 and sells == 0:
        return 50.0

    if buys >= 3 and buy_value >= 100_000 and sells == 0:
        return 95.0
    if buys >= 2 and buy_value >= 50_000:
        score = 80.0
        if sells > 0:
            score -= min(20.0, sells * 10.0)
        return max(30.0, score)
    if buys >= 1:
        score = 65.0
        if sells > buys:
            score -= (sells - buys) * 10.0
        return max(20.0, score)

    return max(10.0, 50.0 - sells * 10.0)


def _score_volume_catalyst(ratio: float) -> float:
    if ratio >= 5.0:
        return 100.0
    if ratio >= 3.0:
        return 80.0 + (ratio - 3.0) * 10.0
    if ratio >= 2.0:
        return 65.0 + (ratio - 2.0) * 15.0
    if ratio >= 1.5:
        return 50.0 + (ratio - 1.5) * 30.0
    return max(20.0, ratio * 33.3)


def score_catalyst(data: CatalystData) -> tuple[float, CatalystBreakdown]:
    """Score catalysts 0-100. Returns (score, breakdown)."""
    breakdown = CatalystBreakdown()
    scores: list[float] = []

    if data.earnings_surprise_pct is not None:
        s = _score_earnings(data.earnings_surprise_pct)
        breakdown.earnings = round(s, 2)
        scores.append(s)

    reg = _score_regulatory(data)
    breakdown.regulatory = round(reg, 2)
    scores.append(reg)

    biz = _score_business_events(data)
    breakdown.business_events = round(biz, 2)
    scores.append(biz)

    insider = _score_insider_activity(data)
    breakdown.insider_activity = round(insider, 2)
    scores.append(insider)

    if data.volume_spike_ratio is not None:
        vol = _score_volume_catalyst(data.volume_spike_ratio)
        breakdown.volume_catalyst = round(vol, 2)
        scores.append(vol)

    if not scores:
        return 0.0, breakdown

    final = sum(scores) / len(scores)
    return round(min(100.0, max(0.0, final)), 2), breakdown
