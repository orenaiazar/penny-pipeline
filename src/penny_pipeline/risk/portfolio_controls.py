"""Sector concentration, cash reserve enforcement, and VaR/CVaR calculations."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal

import numpy as np

logger = logging.getLogger(__name__)

MAX_SECTOR_CONCENTRATION_PCT = Decimal("0.15")
MIN_CASH_RESERVE_PCT = Decimal("0.20")
DEFAULT_VAR_CONFIDENCE = 0.95
DEFAULT_CVAR_CONFIDENCE = 0.95


@dataclass
class SectorExposure:
    sector: str
    total_value: Decimal
    pct_of_nav: Decimal
    over_limit: bool
    excess: Decimal


@dataclass
class SectorConcentrationLimit:
    max_sector_pct: Decimal = MAX_SECTOR_CONCENTRATION_PCT

    def check(
        self, positions: dict[str, Decimal], sectors: dict[str, str], nav: Decimal
    ) -> list[SectorExposure]:
        """Check sector concentration. positions: ticker->value, sectors: ticker->GICS sector."""
        if nav <= 0:
            return []

        sector_totals: dict[str, Decimal] = {}
        for ticker, value in positions.items():
            sector = sectors.get(ticker, "Unknown")
            sector_totals[sector] = sector_totals.get(sector, Decimal("0")) + value

        results = []
        for sector, total in sorted(sector_totals.items()):
            pct = total / nav
            over = pct > self.max_sector_pct
            excess = max(Decimal("0"), total - nav * self.max_sector_pct)
            if over:
                logger.warning(
                    "Sector %s concentration %.1f%% exceeds %.1f%% limit (excess $%s)",
                    sector,
                    float(pct) * 100,
                    float(self.max_sector_pct) * 100,
                    excess,
                )
            results.append(SectorExposure(
                sector=sector, total_value=total, pct_of_nav=pct, over_limit=over, excess=excess
            ))
        return results

    def max_additional_for_sector(
        self, sector: str, positions: dict[str, Decimal], sectors: dict[str, str], nav: Decimal
    ) -> Decimal:
        """How much more $ can be allocated to a given sector before hitting the limit."""
        if nav <= 0:
            return Decimal("0")
        current = Decimal("0")
        for ticker, value in positions.items():
            if sectors.get(ticker) == sector:
                current += value
        limit_value = nav * self.max_sector_pct
        return max(Decimal("0"), limit_value - current)


@dataclass
class CashReserveEnforcer:
    min_cash_pct: Decimal = MIN_CASH_RESERVE_PCT

    def available_for_trading(self, nav: Decimal, cash: Decimal) -> Decimal:
        """Returns how much cash is available for new positions after reserving minimum."""
        min_reserve = nav * self.min_cash_pct
        return max(Decimal("0"), cash - min_reserve)

    def check(self, nav: Decimal, cash: Decimal) -> tuple[bool, Decimal]:
        """Returns (is_compliant, cash_pct_of_nav)."""
        if nav <= 0:
            return True, Decimal("0")
        cash_pct = cash / nav
        compliant = cash_pct >= self.min_cash_pct
        if not compliant:
            logger.warning(
                "Cash reserve %.1f%% below minimum %.1f%%",
                float(cash_pct) * 100,
                float(self.min_cash_pct) * 100,
            )
        return compliant, cash_pct


@dataclass
class VaRResult:
    var: float
    confidence: float
    n_observations: int


@dataclass
class CVaRResult:
    cvar: float
    var: float
    confidence: float
    n_observations: int
    n_tail: int


class VaRCalculator:
    """Empirical (historical simulation) VaR and CVaR — no normal distribution assumption."""

    def value_at_risk(
        self, returns: list[float], confidence: float = DEFAULT_VAR_CONFIDENCE
    ) -> VaRResult:
        if len(returns) < 2:
            return VaRResult(var=0.0, confidence=confidence, n_observations=len(returns))
        arr = np.array(returns)
        var = float(np.percentile(arr, (1 - confidence) * 100))
        return VaRResult(var=var, confidence=confidence, n_observations=len(arr))

    def conditional_var(
        self, returns: list[float], confidence: float = DEFAULT_CVAR_CONFIDENCE
    ) -> CVaRResult:
        if len(returns) < 2:
            return CVaRResult(
                cvar=0.0, var=0.0, confidence=confidence, n_observations=len(returns), n_tail=0
            )
        arr = np.array(returns)
        var_threshold = float(np.percentile(arr, (1 - confidence) * 100))
        tail = arr[arr <= var_threshold]
        cvar = float(np.mean(tail)) if len(tail) > 0 else var_threshold
        return CVaRResult(
            cvar=cvar,
            var=var_threshold,
            confidence=confidence,
            n_observations=len(arr),
            n_tail=len(tail),
        )
