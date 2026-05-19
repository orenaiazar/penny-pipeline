"""CLI for penny pipeline operations."""

from __future__ import annotations

import logging

import click
from sqlalchemy import func, select

from penny_pipeline.config import Settings
from penny_pipeline.db.models import Base, Stock, UniverseStatus
from penny_pipeline.db.session import get_engine, get_session_factory
from penny_pipeline.edgar.ingestion import ingest_filings_for_tickers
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
