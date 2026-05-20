"""Pillar 4: Risk Scoring (20% weight, inverted).

Higher risk score = LOWER composite contribution (inverted).
Flags: auditor changes, promotional activity, dilution risk,
related-party transactions, SEC enforcement actions.
A "clean" stock with no risk flags scores 100; maximum risk scores 0.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class RiskData:
    auditor_changed_12m: bool = False
    auditor_is_big4: bool = True
    has_promo_flags: bool = False
    promo_flag_count: int = 0
    dilution_risk_pct: float | None = None
    has_related_party_transactions: bool = False
    related_party_amount_pct_revenue: float | None = None
    sec_enforcement_action: bool = False
    sec_comment_letters_12m: int = 0
    outstanding_shares_growth_pct: float | None = None
    going_concern_risk: bool = False


@dataclass
class RiskBreakdown:
    auditor: float | None = None
    promotion: float | None = None
    dilution: float | None = None
    related_party: float | None = None
    sec_regulatory: float | None = None


def _score_auditor(data: RiskData) -> float:
    score = 100.0
    if data.auditor_changed_12m:
        score -= 25.0
    if not data.auditor_is_big4:
        score -= 15.0
    return max(0.0, score)


def _score_promotion(data: RiskData) -> float:
    if not data.has_promo_flags:
        return 100.0
    penalty = data.promo_flag_count * 20.0
    return max(0.0, 100.0 - penalty)


def _score_dilution(data: RiskData) -> float:
    score = 100.0
    if data.outstanding_shares_growth_pct is not None:
        growth = data.outstanding_shares_growth_pct
        if growth >= 50:
            score -= 60.0
        elif growth >= 20:
            score -= 40.0
        elif growth >= 10:
            score -= 20.0
        elif growth > 0:
            score -= growth

    if data.dilution_risk_pct is not None:
        if data.dilution_risk_pct >= 30:
            score -= 30.0
        elif data.dilution_risk_pct >= 15:
            score -= 15.0
        elif data.dilution_risk_pct > 0:
            score -= data.dilution_risk_pct * 0.5

    return max(0.0, score)


def _score_related_party(data: RiskData) -> float:
    if not data.has_related_party_transactions:
        return 100.0
    score = 60.0
    if data.related_party_amount_pct_revenue is not None:
        pct = data.related_party_amount_pct_revenue
        if pct >= 20:
            score -= 40.0
        elif pct >= 10:
            score -= 20.0
        elif pct >= 5:
            score -= 10.0
    return max(0.0, score)


def _score_sec_regulatory(data: RiskData) -> float:
    score = 100.0
    if data.sec_enforcement_action:
        score -= 50.0
    if data.going_concern_risk:
        score -= 30.0
    letters = data.sec_comment_letters_12m
    if letters >= 3:
        score -= 20.0
    elif letters >= 1:
        score -= 10.0
    return max(0.0, score)


def score_risk(data: RiskData) -> tuple[float, RiskBreakdown]:
    """Score risk 0-100 (higher = less risky = better). Returns (score, breakdown)."""
    breakdown = RiskBreakdown()
    scores: list[float] = []

    s = _score_auditor(data)
    breakdown.auditor = round(s, 2)
    scores.append(s)

    s = _score_promotion(data)
    breakdown.promotion = round(s, 2)
    scores.append(s)

    s = _score_dilution(data)
    breakdown.dilution = round(s, 2)
    scores.append(s)

    s = _score_related_party(data)
    breakdown.related_party = round(s, 2)
    scores.append(s)

    s = _score_sec_regulatory(data)
    breakdown.sec_regulatory = round(s, 2)
    scores.append(s)

    final = sum(scores) / len(scores)
    return round(min(100.0, max(0.0, final)), 2), breakdown
