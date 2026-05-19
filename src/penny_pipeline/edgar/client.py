from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import date

import httpx

from penny_pipeline.config import Settings

logger = logging.getLogger(__name__)

COMPANY_TICKERS_URL = "https://www.sec.gov/files/company_tickers_exchange.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
EFTS_SEARCH_URL = "https://efts.sec.gov/LATEST/search-index"

FORM_TYPES = ("10-K", "10-Q", "8-K", "4")

EXCHANGE_MAP = {
    "NYSE": "NYSE",
    "NASDAQ": "NASDAQ",
    "Nasdaq": "NASDAQ",
    "NYSEArca": "NYSE",
    "NYSE MKT": "NYSE_AMERICAN",
    "NYSE American": "NYSE_AMERICAN",
    "NYSEAMERICAN": "NYSE_AMERICAN",
    "Cboe": "OTC",
    "OTC": "OTC",
}


@dataclass
class CompanyInfo:
    cik: str
    ticker: str
    name: str
    exchange: str


@dataclass
class FilingRecord:
    cik: str
    accession_number: str
    form_type: str
    filing_date: date
    primary_doc_url: str
    description: str = ""


@dataclass
class EdgarClient:
    settings: Settings = field(default_factory=Settings)
    _last_request_time: float = field(default=0.0, init=False, repr=False)

    def _rate_limit(self) -> None:
        elapsed = time.monotonic() - self._last_request_time
        wait = self.settings.edgar_rate_limit_seconds - elapsed
        if wait > 0:
            time.sleep(wait)
        self._last_request_time = time.monotonic()

    def _get(self, url: str) -> dict:
        self._rate_limit()
        headers = {"User-Agent": self.settings.edgar_user_agent, "Accept": "application/json"}
        with httpx.Client(timeout=30, follow_redirects=True) as client:
            resp = client.get(url, headers=headers)
            resp.raise_for_status()
            return resp.json()

    def fetch_company_tickers(self) -> list[CompanyInfo]:
        data = self._get(COMPANY_TICKERS_URL)
        fields = data.get("fields", [])
        rows = data.get("data", [])

        cik_idx = fields.index("cik")
        name_idx = fields.index("name")
        ticker_idx = fields.index("ticker")
        exchange_idx = fields.index("exchange")

        results: list[CompanyInfo] = []
        for row in rows:
            raw_exchange = str(row[exchange_idx] or "")
            mapped = EXCHANGE_MAP.get(raw_exchange, "")
            if not mapped:
                continue
            results.append(
                CompanyInfo(
                    cik=str(row[cik_idx]).zfill(10),
                    ticker=str(row[ticker_idx]).upper(),
                    name=str(row[name_idx]),
                    exchange=mapped,
                )
            )
        logger.info("Fetched %d companies from SEC tickers file", len(results))
        return results

    def fetch_company_filings(
        self,
        cik: str,
        form_types: tuple[str, ...] = FORM_TYPES,
    ) -> list[FilingRecord]:
        padded_cik = cik.zfill(10)
        url = SUBMISSIONS_URL.format(cik=padded_cik)
        try:
            data = self._get(url)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                logger.warning("CIK %s not found in EDGAR submissions", cik)
                return []
            raise

        recent = data.get("filings", {}).get("recent", {})
        forms = recent.get("form", [])
        acc_numbers = recent.get("accessionNumber", [])
        dates = recent.get("filingDate", [])
        primary_docs = recent.get("primaryDocument", [])
        descriptions = recent.get("primaryDocDescription", [])

        records: list[FilingRecord] = []
        for i, form in enumerate(forms):
            if form not in form_types:
                continue
            acc = acc_numbers[i].replace("-", "")
            doc = primary_docs[i] if i < len(primary_docs) else ""
            filing_url = (
                f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc}/{doc}"
            )
            records.append(
                FilingRecord(
                    cik=padded_cik,
                    accession_number=acc_numbers[i],
                    form_type=form,
                    filing_date=date.fromisoformat(dates[i]),
                    primary_doc_url=filing_url,
                    description=descriptions[i] if i < len(descriptions) else "",
                )
            )
        logger.info("Fetched %d filings for CIK %s", len(records), cik)
        return records

    def search_recent_filings(
        self,
        form_types: tuple[str, ...] = FORM_TYPES,
        start_date: date | None = None,
        end_date: date | None = None,
        max_results: int = 100,
    ) -> list[FilingRecord]:
        params: dict[str, str] = {
            "q": "*",
            "forms": ",".join(form_types),
        }
        if start_date and end_date:
            params["dateRange"] = "custom"
            params["startdt"] = start_date.isoformat()
            params["enddt"] = end_date.isoformat()

        self._rate_limit()
        headers = {"User-Agent": self.settings.edgar_user_agent}
        records: list[FilingRecord] = []

        with httpx.Client(timeout=30, follow_redirects=True) as client:
            resp = client.get(
                f"{self.settings.edgar_base_url}/search-index",
                params=params,
                headers=headers,
            )
            resp.raise_for_status()
            data = resp.json()

        hits = data.get("hits", {}).get("hits", [])
        for hit in hits[:max_results]:
            src = hit.get("_source", {})
            file_date_str = src.get("file_date", "")
            if not file_date_str:
                continue
            records.append(
                FilingRecord(
                    cik=str(src.get("entity_id", "")).zfill(10),
                    accession_number=src.get("adsh", ""),
                    form_type=src.get("file_type", ""),
                    filing_date=date.fromisoformat(file_date_str),
                    primary_doc_url=src.get("file_url", ""),
                    description=src.get("display_names", [""])[0]
                    if src.get("display_names")
                    else "",
                )
            )
        logger.info("Search returned %d filings", len(records))
        return records
