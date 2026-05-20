"""CLI for penny pipeline operations."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

import click
import numpy as np
from sqlalchemy import func, select

from penny_pipeline.config import Settings
from penny_pipeline.db.models import Base, Score, Stock, UniverseStatus
from penny_pipeline.db.session import get_engine, get_session_factory
from penny_pipeline.edgar.ingestion import ingest_filings_for_tickers
from penny_pipeline.scoring.catalyst import CatalystData
from penny_pipeline.scoring.composite import ScoringWeights
from penny_pipeline.scoring.engine import score_ticker
from penny_pipeline.scoring.fundamental import FundamentalData
from penny_pipeline.scoring.persistence import store_score
from penny_pipeline.scoring.risk import RiskData
from penny_pipeline.universe.filters import StockCandidate, apply_filters


@click.group()
@click.option("--db-url", envvar="PENNY_DATABASE_URL", default=None, help="Database URL")
@click.option("-v", "--verbose", is_flag=True, help="Enable verbose logging")
@click.pass_context
def cli(ctx: click.Context, db_url: str | None, verbose: bool) -> None:
    """Penny Stock Research Pipeline CLI."""
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(level=level, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    settings = Settings()
    if db_url:
        settings.database_url = db_url
    ctx.ensure_object(dict)
    ctx.obj["settings"] = settings


@cli.command()
@click.pass_context
def init_db(ctx: click.Context) -> None:
    """Create all database tables."""
    settings: Settings = ctx.obj["settings"]
    engine = get_engine(settings)
    Base.metadata.create_all(engine)
    click.echo("Database tables created.")


@cli.command()
@click.pass_context
def refresh_universe(ctx: click.Context) -> None:
    """Re-run universe filters on all stocks in the database."""
    settings: Settings = ctx.obj["settings"]
    factory = get_session_factory(settings)
    session = factory()

    try:
        stocks = session.execute(select(Stock)).scalars().all()
        if not stocks:
            click.echo("No stocks in database. Load stock data first.")
            return

        active_count = 0
        excluded_count = 0

        for stock in stocks:
            candidate = StockCandidate(
                ticker=stock.ticker,
                company_name=stock.company_name,
                exchange=stock.exchange,
                last_price=stock.last_price,
                market_cap=stock.market_cap,
                avg_daily_volume=stock.avg_daily_volume,
                sec_filing_count=stock.sec_filing_count,
                bid_ask_spread_pct=stock.bid_ask_spread_pct,
            )
            status, reason = apply_filters(candidate)
            stock.status = status
            stock.exclusion_reason = reason
            if status == UniverseStatus.ACTIVE:
                active_count += 1
            else:
                excluded_count += 1

        session.commit()
        click.echo(f"Universe refresh complete: {active_count} active, {excluded_count} excluded.")
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@cli.command()
@click.option("--tickers", "-t", required=True, help="Comma-separated list of tickers")
@click.pass_context
def ingest_edgar(ctx: click.Context, tickers: str) -> None:
    """Fetch SEC EDGAR filings for specified tickers."""
    settings: Settings = ctx.obj["settings"]
    factory = get_session_factory(settings)
    session = factory()
    ticker_list = [t.strip().upper() for t in tickers.split(",") if t.strip()]

    try:
        total = ingest_filings_for_tickers(session, ticker_list, settings)
        session.commit()
        click.echo(f"Ingested {total} new filings for {len(ticker_list)} tickers.")
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@cli.command()
@click.option("--ticker", "-t", required=True, help="Ticker to score")
@click.option("--fundamental-json", type=click.Path(exists=True), help="JSON file with fundamental data")
@click.option("--catalyst-json", type=click.Path(exists=True), help="JSON file with catalyst data")
@click.option("--risk-json", type=click.Path(exists=True), help="JSON file with risk data")
@click.option("--closes", help="Comma-separated closing prices (newest last)")
@click.option("--volumes", help="Comma-separated volumes (newest last)")
@click.option("--persist/--no-persist", default=False, help="Save score to database")
@click.pass_context
def score(
    ctx: click.Context,
    ticker: str,
    fundamental_json: str | None,
    catalyst_json: str | None,
    risk_json: str | None,
    closes: str | None,
    volumes: str | None,
    persist: bool,
) -> None:
    """Score a ticker using the 4-pillar model."""
    settings: Settings = ctx.obj["settings"]

    fund_data = FundamentalData()
    if fundamental_json:
        with open(fundamental_json) as f:
            fund_data = FundamentalData(**json.load(f))

    cat_data = CatalystData()
    if catalyst_json:
        with open(catalyst_json) as f:
            cat_data = CatalystData(**json.load(f))

    risk_data = RiskData()
    if risk_json:
        with open(risk_json) as f:
            risk_data = RiskData(**json.load(f))

    close_arr = np.array([float(x) for x in closes.split(",")]) if closes else np.array([])
    vol_arr = np.array([int(x) for x in volumes.split(",")]) if volumes else np.array([])

    weights = ScoringWeights(
        fundamental=settings.scoring_weight_fundamental,
        technical=settings.scoring_weight_technical,
        catalyst=settings.scoring_weight_catalyst,
        risk=settings.scoring_weight_risk,
    )

    result = score_ticker(
        ticker=ticker.upper(),
        fundamental_data=fund_data,
        closes=close_arr,
        volumes=vol_arr,
        catalyst_data=cat_data,
        risk_data=risk_data,
        weights=weights,
    )

    click.echo(f"Ticker:      {result.ticker}")
    click.echo(f"Scored at:   {result.scored_at.isoformat()}")
    click.echo(f"Fundamental: {result.fundamental_score:.1f}")
    click.echo(f"Technical:   {result.technical_score:.1f}")
    click.echo(f"Catalyst:    {result.catalyst_score:.1f}")
    click.echo(f"Risk:        {result.risk_score:.1f}")
    click.echo(f"Composite:   {result.composite_score:.1f}")
    click.echo(f"Tier:        {result.confidence_tier.value}")

    if persist:
        factory = get_session_factory(settings)
        session = factory()
        try:
            store_score(session, result)
            session.commit()
            click.echo("Score saved to database.")
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


@cli.command()
@click.pass_context
def scores(ctx: click.Context) -> None:
    """Show recent scoring results."""
    settings: Settings = ctx.obj["settings"]
    factory = get_session_factory(settings)
    session = factory()
    try:
        rows = session.execute(
            select(Score).order_by(Score.scored_at.desc()).limit(20)
        ).scalars().all()
        if not rows:
            click.echo("No scores recorded yet.")
            return
        click.echo(f"{'Ticker':<8} {'Composite':>9} {'Tier':>4} {'Fund':>6} {'Tech':>6} {'Cat':>6} {'Risk':>6} {'Scored At'}")
        click.echo("-" * 75)
        for s in rows:
            click.echo(
                f"{s.ticker:<8} {s.composite_score:>9.1f} {s.confidence_tier.value if s.confidence_tier else '?':>4} "
                f"{s.fundamental_score or 0:>6.1f} {s.technical_score or 0:>6.1f} "
                f"{s.catalyst_score or 0:>6.1f} {s.risk_score or 0:>6.1f} "
                f"{s.scored_at.isoformat() if s.scored_at else 'N/A'}"
            )
    finally:
        session.close()


@cli.command()
@click.pass_context
def run_pipeline(ctx: click.Context) -> None:
    """Run the full daily pipeline once (no schedule)."""
    from penny_pipeline.orchestration.flows import daily_pipeline

    settings: Settings = ctx.obj["settings"]
    result = daily_pipeline(settings)
    click.echo(json.dumps({k: str(v) for k, v in result.items()}, indent=2))


@cli.command()
@click.pass_context
def serve_pipeline(ctx: click.Context) -> None:
    """Start the Prefect deployment server with all scheduled flows."""
    from penny_pipeline.orchestration.deploy import run_server

    settings: Settings = ctx.obj["settings"]
    click.echo("Starting Prefect serve with scheduled deployments...")
    run_server(settings)


@cli.command()
@click.option("--port", default=8501, help="Port for Streamlit server")
@click.pass_context
def dashboard(ctx: click.Context, port: int) -> None:
    """Launch the Streamlit dashboard."""
    import subprocess
    import sys

    app_path = str(
        __import__("importlib").resources.files("penny_pipeline.dashboard").joinpath("app.py")
    )
    subprocess.run(
        [sys.executable, "-m", "streamlit", "run", app_path, "--server.port", str(port)],
        check=True,
    )


@cli.command()
@click.pass_context
def ib_info(ctx: click.Context) -> None:
    """Show Interactive Brokers connection info and server details."""
    from penny_pipeline.ib.client import IBClient, IBConnectionError

    settings: Settings = ctx.obj["settings"]
    client = IBClient(settings)
    try:
        info = client.server_info()
        click.echo(f"IB host:         {settings.ib_host}:{settings.ib_port}")
        click.echo(f"Server version:  {info['server_version']}")
        click.echo(f"Connected at:    {info['connection_time']}")
        click.echo(f"Managed accts:   {info['managed_accounts']}")
        click.echo("Status: CONNECTED")
    except IBConnectionError as exc:
        click.echo(f"Status: FAILED — {exc}", err=True)
    finally:
        client.disconnect()


@cli.command()
@click.option("--ticker", "-t", required=True, help="Ticker symbol")
@click.pass_context
def ib_quote(ctx: click.Context, ticker: str) -> None:
    """Fetch realtime IB quote for a ticker."""
    from penny_pipeline.ib.client import IBClient, IBConnectionError

    settings: Settings = ctx.obj["settings"]
    client = IBClient(settings)
    try:
        quote = client.get_quote(ticker.upper())
        if quote is None:
            click.echo(f"No quote data available for {ticker.upper()}")
            return
        click.echo(f"Ticker:  {quote.ticker}")
        click.echo(f"Bid:     {quote.bid:.4f}")
        click.echo(f"Ask:     {quote.ask:.4f}")
        click.echo(f"Last:    {quote.last:.4f}")
        click.echo(f"Volume:  {quote.volume:,}")
        click.echo(f"Open:    {quote.open:.4f}")
        click.echo(f"High:    {quote.high:.4f}")
        click.echo(f"Low:     {quote.low:.4f}")
        click.echo(f"Close:   {quote.close:.4f}")
        click.echo(f"Time:    {quote.timestamp.isoformat()}")
    except IBConnectionError as exc:
        click.echo(f"IB connection failed: {exc}", err=True)
    finally:
        client.disconnect()


@cli.command()
@click.option("--ticker", "-t", required=True, help="Ticker symbol")
@click.option("--duration", default="30 D", help="Duration string (e.g. '30 D', '1 Y')")
@click.pass_context
def ib_bars(ctx: click.Context, ticker: str, duration: str) -> None:
    """Fetch historical daily bars from IB for a ticker."""
    from penny_pipeline.ib.client import IBClient, IBConnectionError

    settings: Settings = ctx.obj["settings"]
    client = IBClient(settings)
    try:
        bars = client.get_historical_bars(ticker.upper(), duration=duration)
        if not bars:
            click.echo(f"No bars returned for {ticker.upper()}")
            return
        click.echo(f"{'Date':<12} {'Open':>8} {'High':>8} {'Low':>8} {'Close':>8} {'Volume':>10}")
        click.echo("-" * 60)
        for b in bars:
            click.echo(
                f"{b.date!s:<12} {b.open:>8.4f} {b.high:>8.4f} {b.low:>8.4f} {b.close:>8.4f} {b.volume:>10,}"
            )
        click.echo(f"\n{len(bars)} bars returned.")
    except IBConnectionError as exc:
        click.echo(f"IB connection failed: {exc}", err=True)
    finally:
        client.disconnect()


@cli.command()
@click.option("--ticker", "-t", required=True, help="Ticker symbol")
@click.pass_context
def ib_options(ctx: click.Context, ticker: str) -> None:
    """Fetch and display option chain summary for a ticker."""
    from penny_pipeline.ib.client import IBClient, IBConnectionError

    settings: Settings = ctx.obj["settings"]
    client = IBClient(settings)
    try:
        chain = client.get_option_chain(ticker.upper())
        if chain is None:
            click.echo(f"No option chain available for {ticker.upper()}")
            return
        click.echo(f"Option chain for {chain.ticker}")
        click.echo(f"  Expiries ({len(chain.expiries)}): {', '.join(str(e) for e in chain.expiries[:6])}")
        click.echo(f"  Strikes:  {len(chain.strikes)} levels, {min(chain.strikes):.2f} – {max(chain.strikes):.2f}")
        click.echo(f"  Contracts fetched: {len(chain.contracts)}")
        if chain.contracts:
            click.echo(f"\n{'Expiry':<12} {'Strike':>8} {'C/P':>3} {'Bid':>7} {'Ask':>7} {'Delta':>7} {'IV':>7}")
            click.echo("-" * 55)
            for c in chain.contracts[:20]:
                click.echo(
                    f"{c.expiry!s:<12} {c.strike:>8.2f} {c.right:>3} "
                    f"{c.bid:>7.3f} {c.ask:>7.3f} {c.delta:>7.3f} {c.implied_vol:>7.3f}"
                )
            if len(chain.contracts) > 20:
                click.echo(f"  ... and {len(chain.contracts) - 20} more contracts")
    except IBConnectionError as exc:
        click.echo(f"IB connection failed: {exc}", err=True)
    finally:
        client.disconnect()


@cli.command()
@click.option("--tickers", "-t", required=True, help="Comma-separated tickers to snapshot")
@click.option("--persist/--no-persist", default=True, help="Save to database")
@click.pass_context
def ib_snapshot(ctx: click.Context, tickers: str, persist: bool) -> None:
    """Snapshot IB quotes for given tickers and optionally persist to DB."""
    from penny_pipeline.ib.client import IBClient, IBConnectionError
    from penny_pipeline.ib.ingestion import store_ib_quotes

    settings: Settings = ctx.obj["settings"]
    ticker_list = [t.strip().upper() for t in tickers.split(",") if t.strip()]
    client = IBClient(settings)
    try:
        quotes = client.get_quotes(ticker_list)
        if not quotes:
            click.echo("No quotes returned")
            return
        click.echo(f"Got {len(quotes)} quotes")
        if persist:
            factory = get_session_factory(settings)
            session = factory()
            try:
                store_ib_quotes(session, quotes)
                session.commit()
                click.echo("Persisted to database.")
            finally:
                session.close()
    except IBConnectionError as exc:
        click.echo(f"IB connection failed: {exc}", err=True)
    finally:
        client.disconnect()


@cli.command()
@click.pass_context
def status(ctx: click.Context) -> None:
    """Show current universe statistics."""
    settings: Settings = ctx.obj["settings"]
    factory = get_session_factory(settings)
    session = factory()

    try:
        total = session.execute(select(func.count(Stock.id))).scalar() or 0
        active = (
            session.execute(
                select(func.count(Stock.id)).where(Stock.status == UniverseStatus.ACTIVE)
            ).scalar()
            or 0
        )
        excluded = (
            session.execute(
                select(func.count(Stock.id)).where(Stock.status == UniverseStatus.EXCLUDED)
            ).scalar()
            or 0
        )
        click.echo(f"Total stocks: {total}")
        click.echo(f"  Active: {active}")
        click.echo(f"  Excluded: {excluded}")
    finally:
        session.close()
