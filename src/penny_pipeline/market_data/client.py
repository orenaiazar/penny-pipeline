"""Polygon.io market data client for OHLCV and quote data."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import date

import httpx

from penny_pipeline.config import Settings

logger = logging.getLogger(__name__)


@dataclass
class OHLCVBar:
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: int
    vwap: float | None = None


@dataclass
class QuoteSnapshot:
    ticker: str
    bid: float
    ask: float
    last: float
    volume: int


class MarketDataClient:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or Settings()
        self.client = httpx.Client(timeout=30.0)
        self._last_request_time = 0.0

    def _rate_limit(self) -> None:
        elapsed = time.monotonic() - self._last_request_time
        wait = 0.25
        if elapsed < wait:
            time.sleep(wait - elapsed)
        self._last_request_time = time.monotonic()

    def _params(self, extra: dict[str, str | int] | None = None) -> dict[str, str | int]:
        p: dict[str, str | int] = {"apiKey": self.settings.polygon_api_key}
        if extra:
            p.update(extra)
        return p

    def get_daily_bars(
        self,
        ticker: str,
        from_date: date,
        to_date: date,
        limit: int = 5000,
    ) -> list[OHLCVBar]:
        self._rate_limit()
        url = (
            f"{self.settings.polygon_base_url}/v2/aggs/ticker/{ticker}"
            f"/range/1/day/{from_date.isoformat()}/{to_date.isoformat()}"
        )
        try:
            resp = self.client.get(url, params=self._params({"adjusted": "true", "sort": "asc", "limit": limit}))
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError as e:
            logger.warning("Polygon daily bars failed for %s: %s", ticker, e)
            return []

        bars: list[OHLCVBar] = []
        for r in data.get("results", []):
            ts_ms = r.get("t", 0)
            bar_date = date.fromtimestamp(ts_ms / 1000)
            bars.append(
                OHLCVBar(
                    date=bar_date,
                    open=r["o"],
                    high=r["h"],
                    low=r["l"],
                    close=r["c"],
                    volume=int(r["v"]),
                    vwap=r.get("vw"),
                )
            )
        return bars

    def get_quote_snapshot(self, ticker: str) -> QuoteSnapshot | None:
        self._rate_limit()
        url = f"{self.settings.polygon_base_url}/v3/quotes/{ticker}"
        try:
            resp = self.client.get(url, params=self._params({"limit": 1, "sort": "timestamp", "order": "desc"}))
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError as e:
            logger.warning("Polygon quote snapshot failed for %s: %s", ticker, e)
            return None

        results = data.get("results", [])
        if not results:
            return None
        q = results[0]
        return QuoteSnapshot(
            ticker=ticker,
            bid=q.get("bid_price", 0.0),
            ask=q.get("ask_price", 0.0),
            last=q.get("ask_price", 0.0),
            volume=0,
        )

    def close(self) -> None:
        self.client.close()
