"""SEC EDGAR filing ingestion via full-text search API (EFTS) and company filings API."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import date, datetime

import httpx
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from penny_pipeline.config import Settings
from penny_pipeline.db.models import FilingType, SECFiling

logger = logging.getLogger(__name__)

FILING_TYPES = ["10-K", "10-Q", "8-K", "4"]
FILING_TYPE_MAP = {
    "10-K": FilingType.FORM_10K,
    "10-Q": FilingType.FORM_10Q,
    "8-K": FilingType.FORM_8K,
    "4": FilingType.FORM_4,
}


@dataclass
class EdgarFilingRecord:
    ticker: str
    cik: str
    accession_number: str
    filing_type: str
    filing_date: date
    accepted_at: datetime | None
    filing_url: str
    description: str | None


class EdgarClient:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or Settings()
        self.client = httpx.Client(
            headers={"User-Agent": self.settings.edgar_user_agent},
            timeout=30.0,
        )
        self._last_request_time = 0.0

    def _rate_limit(self) -> None:
        elapsed = time.monotonic() - self._last_request_time
        if elapsed < self.settings.edgar_rate_limit_seconds:
            time.sleep(self.settings.edgar_rate_limit_seconds - elapsed)
        self._last_request_time = time.monotonic()

    def search_filings(
        self,
        ticker: str,
        filing_types: list[str] | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> list[EdgarFilingRecord]:
        """Search EDGAR full-text search API for filings by ticker."""
        if filing_types is None:
            filing_types = FILING_TYPES

        records: list[EdgarFilingRecord] = []
        for ftype in filing_types:
            self._rate_limit()
            params: dict[str, str | int] = {
                "q": f'"{ticker}"',
                "forms": ftype,
                "dateRange": "custom",
            }
            if date_from:
                params["startdt"] = date_from
            if date_to:
                params["enddt"] = date_to

            try:
                resp = self.client.get(
                    f"{self.settings.edgar_base_url}/search-index",
                    params=params,
                )
                resp.raise_for_status()
                data = resp.json()
            except httpx.HTTPError as e:
                logger.warning("EDGAR search failed for %s/%s: %s", ticker, ftype, e)
                continue

            for hit in data.get("hits", {}).get("hits", []):
                src = hit.get("_source", {})
                accession = src.get("file_num", "") or hit.get("_id", "")
                filing_date_str = src.get("file_date", "")
                try:
                    fdate = date.fromisoformat(filing_date_str) if filing_date_str else date.today()
                except ValueError:
                    fdate = date.today()

                records.append(
                    EdgarFilingRecord(
                        ticker=ticker,
                        cik=src.get("entity_id", ""),
                        accession_number=accession,
                        filing_type=ftype,
                        filing_date=fdate,
                        accepted_at=None,
                        filing_url=(
                            "https://www.sec.gov/Archives/edgar/data/"
                            f"{src.get('entity_id', '')}/{accession}"
                        ),
                        description=src.get("display_names", [None])[0]
                        if src.get("display_names")
                        else None,
                    )
                )

        return records

    def get_company_filings(self, cik: str) -> list[EdgarFilingRecord]:
        """Fetch recent filings from the EDGAR company submissions API."""
        cik_padded = cik.zfill(10)
        self._rate_limit()
        try:
            resp = self.client.get(
                f"https://data.sec.gov/submissions/CIK{cik_padded}.json"
            )
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError as e:
            logger.warning("EDGAR submissions fetch failed for CIK %s: %s", cik, e)
            return []

        ticker = data.get("tickers", [""])[0] if data.get("tickers") else ""
        recent = data.get("filings", {}).get("recent", {})
        forms = recent.get("form", [])
        dates = recent.get("filingDate", [])
        accessions = recent.get("accessionNumber", [])
        primary_docs = recent.get("primaryDocument", [])

        records: list[EdgarFilingRecord] = []
        for i, form in enumerate(forms):
            if form not in FILING_TYPE_MAP:
                continue
            acc = accessions[i] if i < len(accessions) else ""
            fdate_str = dates[i] if i < len(dates) else ""
            try:
                fdate = date.fromisoformat(fdate_str)
            except ValueError:
                fdate = date.today()
            doc = primary_docs[i] if i < len(primary_docs) else ""
            acc_no_dashes = acc.replace("-", "")
            records.append(
                EdgarFilingRecord(
                    ticker=ticker,
                    cik=cik,
                    accession_number=acc,
                    filing_type=form,
                    filing_date=fdate,
                    accepted_at=None,
                    filing_url=f"https://www.sec.gov/Archives/edgar/data/{cik_padded}/{acc_no_dashes}/{doc}",
                    description=None,
                )
            )

        return records

    def close(self) -> None:
        self.client.close()


def store_filings(session: Session, records: list[EdgarFilingRecord]) -> int:
    """Upsert filing records into the database. Returns count of new rows."""
    if not records:
        return 0

    inserted = 0
    for rec in records:
        ft = FILING_TYPE_MAP.get(rec.filing_type)
        if ft is None:
            continue

        stmt = pg_insert(SECFiling).values(
            ticker=rec.ticker,
            cik=rec.cik,
            accession_number=rec.accession_number,
            filing_type=ft,
            filing_date=rec.filing_date,
            accepted_at=rec.accepted_at,
            filing_url=rec.filing_url,
            description=rec.description,
            parsed=False,
        )
        stmt = stmt.on_conflict_do_nothing(index_elements=["accession_number"])
        result = session.execute(stmt)
        if result.rowcount:
            inserted += result.rowcount

    session.flush()
    logger.info("Stored %d new filings out of %d records", inserted, len(records))
    return inserted


def ingest_filings_for_tickers(
    session: Session,
    tickers: list[str],
    settings: Settings | None = None,
) -> int:
    """Ingest EDGAR filings for a list of tickers. Returns total new filings stored."""
    client = EdgarClient(settings)
    total = 0
    try:
        for ticker in tickers:
            logger.info("Fetching EDGAR filings for %s", ticker)
            records = client.search_filings(ticker)
            total += store_filings(session, records)
    finally:
        client.close()
    return total


def bulk_ingest_from_edgar(
    session: Session,
    settings: Settings | None = None,
    max_stocks: int | None = None,
) -> dict[str, int]:
    """Bulk-fetch filings for all stocks in the database.

    Returns dict with companies_loaded and filings_stored counts.
    """
    from sqlalchemy import select

    from penny_pipeline.db.models import Stock

    stocks = session.execute(select(Stock)).scalars().all()
    if max_stocks is not None:
        stocks = stocks[:max_stocks]

    tickers = [s.ticker for s in stocks]
    if not tickers:
        return {"companies_loaded": 0, "filings_stored": 0}

    filings_stored = ingest_filings_for_tickers(session, tickers, settings)

    for stock in stocks:
        count_stmt = select(SECFiling).where(SECFiling.ticker == stock.ticker)
        stock.sec_filing_count = len(session.execute(count_stmt).scalars().all())

    session.flush()
    return {"companies_loaded": len(tickers), "filings_stored": filings_stored}
