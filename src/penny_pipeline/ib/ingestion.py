"""Persist IB realtime data snapshots to the database."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from penny_pipeline.db.models import IBOptionSnapshot, IBRealtimeQuote
from penny_pipeline.ib.types import IBOptionChain, IBQuote

logger = logging.getLogger(__name__)


def store_ib_quote(session: Session, quote: IBQuote) -> IBRealtimeQuote:
    row = IBRealtimeQuote(
        ticker=quote.ticker,
        bid=quote.bid or None,
        ask=quote.ask or None,
        last=quote.last or None,
        volume=quote.volume or None,
        open=quote.open or None,
        high=quote.high or None,
        low=quote.low or None,
        prior_close=quote.close or None,
        captured_at=quote.timestamp.replace(tzinfo=timezone.utc),
    )
    session.add(row)
    return row


def store_ib_quotes(session: Session, quotes: list[IBQuote]) -> int:
    for q in quotes:
        store_ib_quote(session, q)
    return len(quotes)


def store_option_chain(session: Session, chain: IBOptionChain) -> int:
    now = datetime.now(tz=timezone.utc)
    count = 0
    for c in chain.contracts:
        row = IBOptionSnapshot(
            ticker=chain.ticker,
            expiry=c.expiry,
            strike=c.strike,
            right=c.right,
            exchange=c.exchange,
            conid=c.conid,
            bid=c.bid or None,
            ask=c.ask or None,
            last=c.last or None,
            volume=c.volume or None,
            open_interest=c.open_interest or None,
            implied_vol=c.implied_vol or None,
            delta=c.delta or None,
            gamma=c.gamma or None,
            theta=c.theta or None,
            vega=c.vega or None,
            captured_at=now,
        )
        session.add(row)
        count += 1
    return count
