"""Tests for SEC EDGAR ingestion — unit tests only (no network calls)."""

from datetime import date
from unittest.mock import MagicMock

from penny_pipeline.db.models import FilingType
from penny_pipeline.edgar.ingestion import (
    FILING_TYPE_MAP,
    EdgarClient,
    EdgarFilingRecord,
    store_filings,
)


class TestEdgarFilingRecord:
    def test_record_fields(self):
        rec = EdgarFilingRecord(
            ticker="ACME",
            cik="0001234567",
            accession_number="0001234567-24-000001",
            filing_type="10-K",
            filing_date=date(2024, 3, 15),
            accepted_at=None,
            filing_url="https://www.sec.gov/Archives/edgar/data/1234567/0001234567-24-000001",
            description="Annual report",
        )
        assert rec.ticker == "ACME"
        assert rec.filing_type == "10-K"
        assert rec.filing_date == date(2024, 3, 15)


class TestFilingTypeMap:
    def test_all_expected_types_mapped(self):
        assert "10-K" in FILING_TYPE_MAP
        assert "10-Q" in FILING_TYPE_MAP
        assert "8-K" in FILING_TYPE_MAP
        assert "4" in FILING_TYPE_MAP

    def test_mapped_to_correct_enums(self):
        assert FILING_TYPE_MAP["10-K"] == FilingType.FORM_10K
        assert FILING_TYPE_MAP["10-Q"] == FilingType.FORM_10Q
        assert FILING_TYPE_MAP["8-K"] == FilingType.FORM_8K
        assert FILING_TYPE_MAP["4"] == FilingType.FORM_4


class TestStoreFilings:
    def test_empty_records_returns_zero(self):
        session = MagicMock()
        assert store_filings(session, []) == 0
        session.execute.assert_not_called()

    def test_unknown_filing_type_skipped(self):
        session = MagicMock()
        records = [
            EdgarFilingRecord(
                ticker="X",
                cik="123",
                accession_number="acc-1",
                filing_type="UNKNOWN",
                filing_date=date.today(),
                accepted_at=None,
                filing_url="https://example.com",
                description=None,
            )
        ]
        result = store_filings(session, records)
        assert result == 0
        session.execute.assert_not_called()


class TestEdgarClientRateLimit:
    def test_rate_limit_attribute(self):
        from penny_pipeline.config import Settings

        settings = Settings()
        client = EdgarClient(settings)
        assert client.settings.edgar_rate_limit_seconds > 0
        client.close()
