"""Drawdown circuit breakers — independent of signal pipeline."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum

logger = logging.getLogger(__name__)


class CircuitBreakerState(Enum):
    ACTIVE = "ACTIVE"
    TRIPPED = "TRIPPED"
    COOLDOWN = "COOLDOWN"


@dataclass
class CircuitBreakerConfig:
    portfolio_drawdown_limit: Decimal = Decimal("-0.15")
    daily_drawdown_limit: Decimal = Decimal("-0.03")
    weekly_drawdown_limit: Decimal = Decimal("-0.05")


@dataclass
class TripEvent:
    breaker_type: str
    drawdown: Decimal
    limit: Decimal
    tripped_at: datetime
    nav_at_trip: Decimal


@dataclass
class CircuitBreaker:
    config: CircuitBreakerConfig = field(default_factory=CircuitBreakerConfig)
    state: CircuitBreakerState = CircuitBreakerState.ACTIVE
    trip_events: list[TripEvent] = field(default_factory=list)

    def check_portfolio_drawdown(
        self, peak_nav: Decimal, current_nav: Decimal
    ) -> TripEvent | None:
        if peak_nav <= 0:
            return None
        drawdown = (current_nav - peak_nav) / peak_nav
        if drawdown <= self.config.portfolio_drawdown_limit:
            event = TripEvent(
                breaker_type="portfolio",
                drawdown=drawdown,
                limit=self.config.portfolio_drawdown_limit,
                tripped_at=datetime.now(timezone.utc),
                nav_at_trip=current_nav,
            )
            self._trip(event)
            return event
        return None

    def check_daily_drawdown(
        self, day_start_nav: Decimal, current_nav: Decimal
    ) -> TripEvent | None:
        if day_start_nav <= 0:
            return None
        drawdown = (current_nav - day_start_nav) / day_start_nav
        if drawdown <= self.config.daily_drawdown_limit:
            event = TripEvent(
                breaker_type="daily",
                drawdown=drawdown,
                limit=self.config.daily_drawdown_limit,
                tripped_at=datetime.now(timezone.utc),
                nav_at_trip=current_nav,
            )
            self._trip(event)
            return event
        return None

    def check_weekly_drawdown(
        self, week_start_nav: Decimal, current_nav: Decimal
    ) -> TripEvent | None:
        if week_start_nav <= 0:
            return None
        drawdown = (current_nav - week_start_nav) / week_start_nav
        if drawdown <= self.config.weekly_drawdown_limit:
            event = TripEvent(
                breaker_type="weekly",
                drawdown=drawdown,
                limit=self.config.weekly_drawdown_limit,
                tripped_at=datetime.now(timezone.utc),
                nav_at_trip=current_nav,
            )
            self._trip(event)
            return event
        return None

    def check_all(
        self,
        peak_nav: Decimal,
        day_start_nav: Decimal,
        week_start_nav: Decimal,
        current_nav: Decimal,
    ) -> list[TripEvent]:
        events = []
        for check, ref_nav in [
            (self.check_portfolio_drawdown, peak_nav),
            (self.check_daily_drawdown, day_start_nav),
            (self.check_weekly_drawdown, week_start_nav),
        ]:
            event = check(ref_nav, current_nav)
            if event:
                events.append(event)
        return events

    def _trip(self, event: TripEvent) -> None:
        self.state = CircuitBreakerState.TRIPPED
        self.trip_events.append(event)
        logger.critical(
            "CIRCUIT BREAKER TRIPPED: %s drawdown %.2f%% (limit %.2f%%)",
            event.breaker_type,
            float(event.drawdown) * 100,
            float(event.limit) * 100,
        )

    def reset(self) -> None:
        self.state = CircuitBreakerState.ACTIVE
        logger.info("Circuit breaker reset to ACTIVE")

    @property
    def is_tripped(self) -> bool:
        return self.state == CircuitBreakerState.TRIPPED
