"""Position sizing with fractional Kelly criterion and hard limits."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal

logger = logging.getLogger(__name__)

MAX_SINGLE_POSITION_PCT = Decimal("0.02")
DEFAULT_KELLY_FRACTION = Decimal("0.25")


@dataclass
class PositionSizingResult:
    ticker: str
    shares: int
    position_value: Decimal
    position_pct_of_nav: Decimal
    kelly_raw: Decimal
    kelly_fractional: Decimal
    capped: bool
    rejection_reason: str | None = None


def kelly_criterion(win_rate: Decimal, avg_win: Decimal, avg_loss: Decimal) -> Decimal:
    """Full Kelly fraction: f* = (p * b - q) / b where b = avg_win/avg_loss."""
    if avg_loss == 0:
        return Decimal("0")
    b = avg_win / avg_loss
    q = Decimal("1") - win_rate
    f_star = (win_rate * b - q) / b
    return max(f_star, Decimal("0"))


class PositionSizer:
    def __init__(
        self,
        nav: Decimal,
        max_single_position_pct: Decimal = MAX_SINGLE_POSITION_PCT,
        kelly_fraction: Decimal = DEFAULT_KELLY_FRACTION,
    ):
        self.nav = nav
        self.max_single_position_pct = max_single_position_pct
        self.kelly_fraction = kelly_fraction

    def calculate(
        self,
        ticker: str,
        price: Decimal,
        win_rate: Decimal,
        avg_win: Decimal,
        avg_loss: Decimal,
    ) -> PositionSizingResult:
        if price <= 0:
            return PositionSizingResult(
                ticker=ticker,
                shares=0,
                position_value=Decimal("0"),
                position_pct_of_nav=Decimal("0"),
                kelly_raw=Decimal("0"),
                kelly_fractional=Decimal("0"),
                capped=False,
                rejection_reason="price must be positive",
            )

        if self.nav <= 0:
            return PositionSizingResult(
                ticker=ticker,
                shares=0,
                position_value=Decimal("0"),
                position_pct_of_nav=Decimal("0"),
                kelly_raw=Decimal("0"),
                kelly_fractional=Decimal("0"),
                capped=False,
                rejection_reason="NAV must be positive",
            )

        raw_kelly = kelly_criterion(win_rate, avg_win, avg_loss)
        fractional_kelly = raw_kelly * self.kelly_fraction

        capped = False
        target_pct = fractional_kelly
        if target_pct > self.max_single_position_pct:
            target_pct = self.max_single_position_pct
            capped = True

        target_value = self.nav * target_pct
        shares = int(target_value / price)
        actual_value = Decimal(str(shares)) * price
        actual_pct = actual_value / self.nav if self.nav > 0 else Decimal("0")

        rejection = None
        if shares == 0 and target_pct > 0:
            rejection = "position value too small for a single share"

        logger.info(
            "Position sizing %s: kelly_raw=%.4f frac=%.4f target_pct=%.4f shares=%d capped=%s",
            ticker,
            raw_kelly,
            fractional_kelly,
            target_pct,
            shares,
            capped,
        )

        return PositionSizingResult(
            ticker=ticker,
            shares=shares,
            position_value=actual_value,
            position_pct_of_nav=actual_pct,
            kelly_raw=raw_kelly,
            kelly_fractional=fractional_kelly,
            capped=capped,
            rejection_reason=rejection,
        )
