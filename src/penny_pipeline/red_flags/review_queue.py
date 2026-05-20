"""Manual review queue — flagged items queued for human review before action."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime

from penny_pipeline.red_flags.types import FlagType, RedFlagResult, Severity

logger = logging.getLogger(__name__)


@dataclass
class ReviewItem:
    id: int
    ticker: str
    flag_type: FlagType
    severity: Severity
    description: str
    evidence: str
    auto_exclude: bool
    status: str = "PENDING"
    reviewer_notes: str | None = None
    queued_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    reviewed_at: datetime | None = None


class ReviewQueue:
    """In-memory review queue for flagged items. Persists via DB in production."""

    def __init__(self) -> None:
        self._items: list[ReviewItem] = []
        self._next_id: int = 1

    def enqueue(self, flag: RedFlagResult) -> ReviewItem:
        item = ReviewItem(
            id=self._next_id,
            ticker=flag.ticker,
            flag_type=flag.flag_type,
            severity=flag.severity,
            description=flag.description,
            evidence=flag.evidence,
            auto_exclude=flag.auto_exclude,
        )
        self._items.append(item)
        self._next_id += 1
        logger.info(
            "Queued review item #%d: %s %s (%s)",
            item.id,
            item.ticker,
            item.flag_type.value,
            item.severity.value,
        )
        return item

    def approve(self, item_id: int, notes: str | None = None) -> ReviewItem:
        item = self._get(item_id)
        item.status = "APPROVED"
        item.reviewer_notes = notes
        item.reviewed_at = datetime.now(UTC)
        return item

    def reject(self, item_id: int, notes: str | None = None) -> ReviewItem:
        item = self._get(item_id)
        item.status = "REJECTED"
        item.reviewer_notes = notes
        item.reviewed_at = datetime.now(UTC)
        return item

    def escalate(self, item_id: int, notes: str | None = None) -> ReviewItem:
        item = self._get(item_id)
        item.status = "ESCALATED"
        item.reviewer_notes = notes
        item.reviewed_at = datetime.now(UTC)
        return item

    def pending(self) -> list[ReviewItem]:
        return [i for i in self._items if i.status == "PENDING"]

    def by_ticker(self, ticker: str) -> list[ReviewItem]:
        return [i for i in self._items if i.ticker == ticker]

    def by_severity(self, severity: Severity) -> list[ReviewItem]:
        return [i for i in self._items if i.severity == severity]

    def all_items(self) -> list[ReviewItem]:
        return list(self._items)

    def summary(self) -> dict[str, int]:
        counts: dict[str, int] = {"PENDING": 0, "APPROVED": 0, "REJECTED": 0, "ESCALATED": 0}
        for item in self._items:
            counts[item.status] = counts.get(item.status, 0) + 1
        return counts

    def _get(self, item_id: int) -> ReviewItem:
        for item in self._items:
            if item.id == item_id:
                return item
        raise ValueError(f"Review item #{item_id} not found")
