"""Interactive Brokers API client via ib_insync (TWS/Gateway on port 7497).

Connects to the local TWS/IB Gateway in read-only mode. All operations are
synchronous wrappers around ib_insync so callers don't need to manage an event loop.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import contextmanager
from datetime import date, datetime
from typing import Generator

# Python 3.14+ removed implicit event loop creation; create one if absent so
# ib_insync (via eventkit) can import successfully in non-async contexts.
try:
    asyncio.get_event_loop()
except RuntimeError:
    asyncio.set_event_loop(asyncio.new_event_loop())

from ib_insync import IB, Contract, Option, Stock  # type: ignore[import-untyped]  # noqa: E402

from penny_pipeline.config import Settings
from penny_pipeline.ib.types import (
    IBBar,
    IBOptionChain,
    IBOptionContract,
    IBQuote,
    IBTicker,
)

logger = logging.getLogger(__name__)


class IBConnectionError(RuntimeError):
    pass


class IBClient:
    """Synchronous IB API client backed by ib_insync."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or Settings()
        self._ib = IB()

    # ------------------------------------------------------------------
    # Connection lifecycle
    # ------------------------------------------------------------------

    def connect(self) -> None:
        if self._ib.isConnected():
            return
        try:
            self._ib.connect(
                host=self.settings.ib_host,
                port=self.settings.ib_port,
                clientId=self.settings.ib_client_id,
                readonly=self.settings.ib_readonly,
                timeout=self.settings.ib_timeout,
            )
            logger.info(
                "Connected to IB API at %s:%s (clientId=%s)",
                self.settings.ib_host,
                self.settings.ib_port,
                self.settings.ib_client_id,
            )
        except Exception as exc:
            raise IBConnectionError(
                f"Cannot connect to IB API at "
                f"{self.settings.ib_host}:{self.settings.ib_port}: {exc}"
            ) from exc

    def disconnect(self) -> None:
        if self._ib.isConnected():
            self._ib.disconnect()
            logger.info("Disconnected from IB API")

    def is_connected(self) -> bool:
        return self._ib.isConnected()

    # ------------------------------------------------------------------
    # Server info
    # ------------------------------------------------------------------

    def server_info(self) -> dict[str, str | int]:
        self.connect()
        stats = self._ib.client.connectionStats()
        return {
            "server_version": self._ib.client.serverVersion(),
            "host": self.settings.ib_host,
            "port": self.settings.ib_port,
            "client_id": self.settings.ib_client_id,
            "managed_accounts": ",".join(self._ib.managedAccounts()),
            "bytes_recv": stats.numBytesRecv if stats else 0,
            "messages_recv": stats.numMsgRecv if stats else 0,
        }

    # ------------------------------------------------------------------
    # Realtime quotes (snapshot)
    # ------------------------------------------------------------------

    def get_quote(self, ticker: str, exchange: str = "SMART", currency: str = "USD") -> IBQuote | None:
        self.connect()
        contract = Stock(ticker, exchange, currency)
        try:
            self._ib.qualifyContracts(contract)
            # Request delayed data (type 3) as fallback when live subscription is absent
            self._ib.reqMarketDataType(3)
            ticker_data = self._ib.reqMktData(contract, "", True, False)
            self._ib.sleep(1.5)  # wait for snapshot data
            self._ib.cancelMktData(contract)
        except Exception as exc:
            logger.warning("Failed to get quote for %s: %s", ticker, exc)
            return None

        def _safe(val: object) -> float:
            try:
                f = float(val)  # type: ignore[arg-type]
                return f if f == f else 0.0  # NaN check
            except (TypeError, ValueError):
                return 0.0

        def _safe_int(val: object) -> int:
            try:
                f = float(val)  # type: ignore[arg-type]
                return int(f) if f == f else 0
            except (TypeError, ValueError):
                return 0

        return IBQuote(
            ticker=ticker,
            bid=_safe(ticker_data.bid),
            ask=_safe(ticker_data.ask),
            last=_safe(ticker_data.last),
            volume=_safe_int(ticker_data.volume),
            open=_safe(ticker_data.open),
            high=_safe(ticker_data.high),
            low=_safe(ticker_data.low),
            close=_safe(ticker_data.close),
            timestamp=datetime.utcnow(),
        )

    def get_quotes(self, tickers: list[str], exchange: str = "SMART", currency: str = "USD") -> list[IBQuote]:
        results: list[IBQuote] = []
        for ticker in tickers:
            q = self.get_quote(ticker, exchange, currency)
            if q:
                results.append(q)
        return results

    # ------------------------------------------------------------------
    # Historical OHLCV bars
    # ------------------------------------------------------------------

    def get_historical_bars(
        self,
        ticker: str,
        end_date: date | None = None,
        duration: str = "30 D",
        bar_size: str = "1 day",
        exchange: str = "SMART",
        currency: str = "USD",
    ) -> list[IBBar]:
        self.connect()
        contract = Stock(ticker, exchange, currency)
        try:
            self._ib.qualifyContracts(contract)
            end_str = end_date.strftime("%Y%m%d 23:59:59") if end_date else ""
            bars = self._ib.reqHistoricalData(
                contract,
                endDateTime=end_str,
                durationStr=duration,
                barSizeSetting=bar_size,
                whatToShow="TRADES",
                useRTH=True,
                formatDate=1,
            )
        except Exception as exc:
            logger.warning("Historical bars failed for %s: %s", ticker, exc)
            return []

        result: list[IBBar] = []
        for bar in bars:
            try:
                bar_date = bar.date if isinstance(bar.date, date) else datetime.strptime(str(bar.date), "%Y%m%d").date()
                result.append(
                    IBBar(
                        ticker=ticker,
                        date=bar_date,
                        open=float(bar.open),
                        high=float(bar.high),
                        low=float(bar.low),
                        close=float(bar.close),
                        volume=int(bar.volume),
                        average=float(bar.average),
                        bar_count=int(bar.barCount),
                    )
                )
            except Exception as exc:
                logger.debug("Skipping malformed bar for %s: %s", ticker, exc)
        return result

    # ------------------------------------------------------------------
    # Options chains
    # ------------------------------------------------------------------

    def get_option_chain(
        self,
        ticker: str,
        exchange: str = "SMART",
        currency: str = "USD",
        max_contracts: int = 200,
    ) -> IBOptionChain | None:
        self.connect()
        underlying = Stock(ticker, exchange, currency)
        try:
            self._ib.qualifyContracts(underlying)
            chains = self._ib.reqSecDefOptParams(
                underlying.symbol, "", underlying.secType, underlying.conId
            )
        except Exception as exc:
            logger.warning("Option chain request failed for %s: %s", ticker, exc)
            return None

        if not chains:
            return None

        # Pick the most liquid exchange (CBOE preferred, then first)
        chain = next((c for c in chains if c.exchange == "CBOE"), chains[0])
        expiries = sorted(chain.expirations)[:6]  # nearest 6 expiries
        strikes = sorted(chain.strikes)

        all_expiry_dates: list[date] = []
        for exp in expiries:
            try:
                all_expiry_dates.append(datetime.strptime(exp, "%Y%m%d").date())
            except ValueError:
                pass

        contracts: list[IBOptionContract] = []
        built: list[Option] = []
        for exp in expiries[:4]:
            for strike in strikes:
                for right in ("C", "P"):
                    opt = Option(ticker, exp, strike, right, chain.exchange, currency=currency)
                    built.append(opt)
                    if len(built) >= max_contracts:
                        break
                if len(built) >= max_contracts:
                    break
            if len(built) >= max_contracts:
                break

        # Qualify in batch
        try:
            qualified = self._ib.qualifyContracts(*built)
        except Exception as exc:
            logger.warning("Contract qualification failed for %s options: %s", ticker, exc)
            qualified = []

        # Request market data for qualified contracts
        ticker_map: dict[int, Contract] = {}
        for c in qualified:
            try:
                td = self._ib.reqMktData(c, "100,101,106", True, False)
                ticker_map[c.conId] = td  # type: ignore[assignment]
            except Exception:
                pass

        if ticker_map:
            self._ib.sleep(1.5)

        for c in qualified:
            td = ticker_map.get(c.conId)  # type: ignore[arg-type]
            try:
                exp_date = datetime.strptime(c.lastTradeDateOrContractMonth, "%Y%m%d").date()
            except (ValueError, AttributeError):
                exp_date = date.today()

            def _s(v: float | None) -> float:
                return float(v) if v is not None and v == v else 0.0  # noqa: PLR0124

            greeks = getattr(td, "modelGreeks", None) if td else None
            contracts.append(
                IBOptionContract(
                    ticker=ticker,
                    expiry=exp_date,
                    strike=float(c.strike),
                    right=c.right,
                    exchange=c.exchange,
                    currency=c.currency,
                    conid=c.conId,
                    multiplier=float(c.multiplier or 100),
                    bid=_s(getattr(td, "bid", None)) if td else 0.0,
                    ask=_s(getattr(td, "ask", None)) if td else 0.0,
                    last=_s(getattr(td, "last", None)) if td else 0.0,
                    volume=int(getattr(td, "volume", 0) or 0) if td else 0,
                    open_interest=int(getattr(td, "openInterest", 0) or 0) if td else 0,
                    implied_vol=_s(getattr(greeks, "impliedVol", None)) if greeks else 0.0,
                    delta=_s(getattr(greeks, "delta", None)) if greeks else 0.0,
                    gamma=_s(getattr(greeks, "gamma", None)) if greeks else 0.0,
                    theta=_s(getattr(greeks, "theta", None)) if greeks else 0.0,
                    vega=_s(getattr(greeks, "vega", None)) if greeks else 0.0,
                )
            )

        # Cancel all market data subscriptions
        for c in qualified:
            try:
                self._ib.cancelMktData(c)
            except Exception:
                pass

        return IBOptionChain(
            ticker=ticker,
            expiries=all_expiry_dates,
            strikes=strikes,
            contracts=contracts,
        )

    # ------------------------------------------------------------------
    # Contract lookup
    # ------------------------------------------------------------------

    def search_tickers(self, pattern: str) -> list[IBTicker]:
        self.connect()
        try:
            details = self._ib.reqMatchingSymbols(pattern)
        except Exception as exc:
            logger.warning("Symbol search failed for %r: %s", pattern, exc)
            return []
        results: list[IBTicker] = []
        for d in details:
            c = d.contract
            results.append(
                IBTicker(
                    ticker=c.symbol,
                    conid=c.conId,
                    exchange=c.primaryExchange or c.exchange,
                    currency=c.currency,
                    sec_type=c.secType,
                )
            )
        return results

    # ------------------------------------------------------------------
    # Context manager support
    # ------------------------------------------------------------------

    def __enter__(self) -> IBClient:
        self.connect()
        return self

    def __exit__(self, *_: object) -> None:
        self.disconnect()


@contextmanager
def ib_client(settings: Settings | None = None) -> Generator[IBClient, None, None]:
    client = IBClient(settings)
    try:
        client.connect()
        yield client
    finally:
        client.disconnect()
