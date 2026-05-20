"""Pillar 1: Fundamental Scoring (30% weight).

Scores based on: revenue growth, gross/operating margins, cash burn rate,
debt-to-equity ratio, and insider/institutional ownership.
Each sub-factor produces a 0-100 sub-score; the pillar score is the
equal-weighted average of available sub-factors.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class FundamentalData:
    revenue_growth_pct: float | None = None
    gross_margin_pct: float | None = None
    operating_margin_pct: float | None = None
    cash_burn_months: float | None = None
    debt_to_equity: float | None = None
    insider_ownership_pct: float | None = None
    institutional_ownership_pct: float | None = None


@dataclass
class FundamentalBreakdown:
    revenue_growth: float | None = None
    margins: float | None = None
    cash_burn: float | None = None
    leverage: float | None = None
    ownership: float | None = None


def _score_revenue_growth(pct: float) -> float:
    if pct >= 50:
        return 100.0
    if pct >= 25:
        return 70.0 + (pct - 25) * (30.0 / 25)
    if pct >= 10:
        return 50.0 + (pct - 10) * (20.0 / 15)
    if pct >= 0:
        return 30.0 + pct * (20.0 / 10)
    if pct >= -10:
        return 15.0 + (pct + 10) * (15.0 / 10)
    return max(0.0, 15.0 + pct + 10)


def _score_margins(gross: float | None, operating: float | None) -> float | None:
    scores: list[float] = []
    if gross is not None:
        if gross >= 60:
            scores.append(100.0)
        elif gross >= 40:
            scores.append(70.0 + (gross - 40) * (30.0 / 20))
        elif gross >= 20:
            scores.append(40.0 + (gross - 20) * (30.0 / 20))
        elif gross >= 0:
            scores.append(20.0 + gross)
        else:
            scores.append(max(0.0, 20.0 + gross))
    if operating is not None:
        if operating >= 20:
            scores.append(100.0)
        elif operating >= 10:
            scores.append(70.0 + (operating - 10) * 3.0)
        elif operating >= 0:
            scores.append(40.0 + operating * 3.0)
        elif operating >= -20:
            scores.append(max(0.0, 40.0 + operating * 2.0))
        else:
            scores.append(0.0)
    return sum(scores) / len(scores) if scores else None


def _score_cash_burn(months: float) -> float:
    if months >= 24:
        return 100.0
    if months >= 12:
        return 70.0 + (months - 12) * (30.0 / 12)
    if months >= 6:
        return 40.0 + (months - 6) * (30.0 / 6)
    if months >= 3:
        return 15.0 + (months - 3) * (25.0 / 3)
    return max(0.0, months * 5.0)


def _score_leverage(debt_to_equity: float) -> float:
    if debt_to_equity <= 0.3:
        return 100.0
    if debt_to_equity <= 0.6:
        return 70.0 + (0.6 - debt_to_equity) * (30.0 / 0.3)
    if debt_to_equity <= 1.0:
        return 40.0 + (1.0 - debt_to_equity) * (30.0 / 0.4)
    if debt_to_equity <= 2.0:
        return 10.0 + (2.0 - debt_to_equity) * 30.0
    return 0.0


def _score_ownership(insider_pct: float | None, institutional_pct: float | None) -> float | None:
    scores: list[float] = []
    if insider_pct is not None:
        if 10 <= insider_pct <= 40:
            scores.append(100.0)
        elif insider_pct > 40:
            scores.append(max(40.0, 100.0 - (insider_pct - 40) * 1.5))
        elif insider_pct >= 5:
            scores.append(60.0 + (insider_pct - 5) * 8.0)
        else:
            scores.append(max(0.0, insider_pct * 12.0))
    if institutional_pct is not None:
        if 20 <= institutional_pct <= 60:
            scores.append(100.0)
        elif institutional_pct > 60:
            scores.append(max(50.0, 100.0 - (institutional_pct - 60) * 1.25))
        elif institutional_pct >= 5:
            scores.append(40.0 + (institutional_pct - 5) * 4.0)
        else:
            scores.append(max(0.0, institutional_pct * 8.0))
    return sum(scores) / len(scores) if scores else None


def score_fundamental(data: FundamentalData) -> tuple[float, FundamentalBreakdown]:
    """Score fundamentals 0-100. Returns (score, breakdown)."""
    breakdown = FundamentalBreakdown()
    scores: list[float] = []

    if data.revenue_growth_pct is not None:
        s = _score_revenue_growth(data.revenue_growth_pct)
        breakdown.revenue_growth = round(s, 2)
        scores.append(s)

    margin_s = _score_margins(data.gross_margin_pct, data.operating_margin_pct)
    if margin_s is not None:
        breakdown.margins = round(margin_s, 2)
        scores.append(margin_s)

    if data.cash_burn_months is not None:
        s = _score_cash_burn(data.cash_burn_months)
        breakdown.cash_burn = round(s, 2)
        scores.append(s)

    if data.debt_to_equity is not None:
        s = _score_leverage(data.debt_to_equity)
        breakdown.leverage = round(s, 2)
        scores.append(s)

    own_s = _score_ownership(data.insider_ownership_pct, data.institutional_ownership_pct)
    if own_s is not None:
        breakdown.ownership = round(own_s, 2)
        scores.append(own_s)

    if not scores:
        return 0.0, breakdown

    final = sum(scores) / len(scores)
    return round(min(100.0, max(0.0, final)), 2), breakdown
