"""Correlation monitoring with regime shift detection."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum

import numpy as np

logger = logging.getLogger(__name__)

REGIME_THRESHOLD = 0.5


class RegimeState(Enum):
    NORMAL = "NORMAL"
    HIGH_CORRELATION = "HIGH_CORRELATION"


@dataclass
class CorrelationUpdate:
    matrix: np.ndarray
    tickers: list[str]
    avg_pairwise: float
    regime: RegimeState
    computed_at: datetime


@dataclass
class CorrelationMonitor:
    tickers: list[str] = field(default_factory=list)
    regime: RegimeState = RegimeState.NORMAL
    regime_threshold: float = REGIME_THRESHOLD
    history: list[CorrelationUpdate] = field(default_factory=list)

    def update(self, returns: dict[str, list[float]]) -> CorrelationUpdate:
        """Compute correlation matrix from a dict of ticker -> return series."""
        tickers = sorted(returns.keys())
        if len(tickers) < 2:
            matrix = np.array([[1.0]]) if len(tickers) == 1 else np.array([])
            update = CorrelationUpdate(
                matrix=matrix,
                tickers=tickers,
                avg_pairwise=0.0,
                regime=RegimeState.NORMAL,
                computed_at=datetime.now(timezone.utc),
            )
            self.tickers = tickers
            self.history.append(update)
            return update

        min_len = min(len(v) for v in returns.values())
        data = np.array([returns[t][:min_len] for t in tickers])
        corr_matrix = np.corrcoef(data)
        np.fill_diagonal(corr_matrix, 0.0)
        n = len(tickers)
        num_pairs = n * (n - 1) / 2
        avg_pairwise = float(np.sum(np.triu(corr_matrix, k=1)) / num_pairs) if num_pairs > 0 else 0.0

        regime = (
            RegimeState.HIGH_CORRELATION
            if avg_pairwise > self.regime_threshold
            else RegimeState.NORMAL
        )

        if regime != self.regime:
            logger.warning(
                "Correlation regime shift: %s -> %s (avg pairwise: %.3f)",
                self.regime.value,
                regime.value,
                avg_pairwise,
            )

        self.regime = regime
        self.tickers = tickers

        update = CorrelationUpdate(
            matrix=corr_matrix,
            tickers=tickers,
            avg_pairwise=avg_pairwise,
            regime=regime,
            computed_at=datetime.now(timezone.utc),
        )
        self.history.append(update)
        return update

    def position_reduction_factor(self) -> float:
        """Returns a scaling factor for position sizes during high-correlation regimes."""
        if self.regime == RegimeState.HIGH_CORRELATION:
            return 0.5
        return 1.0
