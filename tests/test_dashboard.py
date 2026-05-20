"""Tests for dashboard query layer."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from penny_pipeline.dashboard.queries import (
    get_latest_scores,
    get_open_positions,
    get_recent_alerts,
    get_red_flags_summary,
    get_score_history,
    get_tier_ab_entries,
    get_tier_distribution,
    get_universe_summary,
)
from penny_pipeline.db.models import (
    Alert,
    AlertSeverity,
    Base,
    ConfidenceTier,
    Exchange,
    Position,
    RedFlag,
    RedFlagSeverity,
    RedFlagType,
    Score,
    Stock,
    UniverseStatus,
)


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    yield session
    session.close()


@pytest.fixture
def populated_session(db_session: Session):
    now = datetime.now(UTC)
    yesterday = now - timedelta(hours=20)

    db_session.add_all([
        Stock(ticker="AAA", company_name="Alpha", exchange=Exchange.NYSE,
              status=UniverseStatus.ACTIVE),
        Stock(ticker="BBB", company_name="Beta", exchange=Exchange.NASDAQ,
              status=UniverseStatus.ACTIVE),
        Stock(ticker="CCC", company_name="Gamma", exchange=Exchange.OTC,
              status=UniverseStatus.EXCLUDED, exclusion_reason="low volume"),
    ])

    db_session.add_all([
        Score(ticker="AAA", scored_at=yesterday,
              fundamental_score=Decimal("80"), technical_score=Decimal("70"),
              catalyst_score=Decimal("75"), risk_score=Decimal("85"),
              composite_score=Decimal("77"), confidence_tier=ConfidenceTier.A),
        Score(ticker="AAA", scored_at=now,
              fundamental_score=Decimal("82"), technical_score=Decimal("72"),
              catalyst_score=Decimal("76"), risk_score=Decimal("86"),
              composite_score=Decimal("79"), confidence_tier=ConfidenceTier.A),
        Score(ticker="BBB", scored_at=now,
              fundamental_score=Decimal("60"), technical_score=Decimal("55"),
              catalyst_score=Decimal("58"), risk_score=Decimal("50"),
              composite_score=Decimal("56"), confidence_tier=ConfidenceTier.B),
        Score(ticker="CCC", scored_at=now,
              fundamental_score=Decimal("30"), technical_score=Decimal("25"),
              catalyst_score=Decimal("20"), risk_score=Decimal("35"),
              composite_score=Decimal("28"), confidence_tier=ConfidenceTier.D),
    ])

    db_session.add_all([
        Alert(alert_type="drawdown", severity=AlertSeverity.WARNING,
              ticker="AAA", message="Daily drawdown -2.5%"),
        Alert(alert_type="system", severity=AlertSeverity.CRITICAL,
              ticker=None, message="IB API disconnected"),
    ])

    db_session.add_all([
        Position(ticker="AAA", quantity=1000, avg_entry_price=Decimal("2.50"),
                 current_price=Decimal("2.75"), unrealized_pnl=Decimal("250.00"),
                 status="open", opened_at=yesterday),
        Position(ticker="BBB", quantity=500, avg_entry_price=Decimal("1.20"),
                 current_price=Decimal("1.10"), unrealized_pnl=Decimal("-50.00"),
                 status="open", opened_at=yesterday),
        Position(ticker="CCC", quantity=200, avg_entry_price=Decimal("0.80"),
                 current_price=Decimal("0.85"), status="closed",
                 closed_at=now),
    ])

    db_session.add(
        RedFlag(ticker="CCC", flag_type=RedFlagType.SHELL_COMPANY,
                severity=RedFlagSeverity.HIGH,
                description="No revenue, minimal operations")
    )

    db_session.commit()
    return db_session


class TestGetLatestScores:
    def test_empty_db(self, db_session: Session):
        df = get_latest_scores(db_session)
        assert isinstance(df, pd.DataFrame)
        assert df.empty

    def test_returns_latest_per_ticker(self, populated_session: Session):
        df = get_latest_scores(populated_session)
        assert len(df) == 3
        aaa = df[df["ticker"] == "AAA"].iloc[0]
        assert aaa["composite_score"] == 79.0

    def test_ordered_by_composite_desc(self, populated_session: Session):
        df = get_latest_scores(populated_session)
        composites = df["composite_score"].tolist()
        assert composites == sorted(composites, reverse=True)


class TestGetTierABEntries:
    def test_empty_db(self, db_session: Session):
        df = get_tier_ab_entries(db_session)
        assert df.empty

    def test_returns_only_a_and_b(self, populated_session: Session):
        df = get_tier_ab_entries(populated_session, since_hours=48)
        tiers = set(df["confidence_tier"].tolist())
        assert tiers <= {"A", "B"}
        assert "D" not in tiers

    def test_respects_time_window(self, populated_session: Session):
        df = get_tier_ab_entries(populated_session, since_hours=1)
        assert len(df) <= 2


class TestGetRecentAlerts:
    def test_empty_db(self, db_session: Session):
        df = get_recent_alerts(db_session)
        assert df.empty

    def test_returns_alerts(self, populated_session: Session):
        df = get_recent_alerts(populated_session)
        assert len(df) == 2
        assert "CRITICAL" in df["severity"].values


class TestGetOpenPositions:
    def test_empty_db(self, db_session: Session):
        df = get_open_positions(db_session)
        assert df.empty

    def test_excludes_closed(self, populated_session: Session):
        df = get_open_positions(populated_session)
        assert len(df) == 2
        assert "CCC" not in df["ticker"].values

    def test_pnl_calculated(self, populated_session: Session):
        df = get_open_positions(populated_session)
        aaa = df[df["ticker"] == "AAA"].iloc[0]
        assert aaa["unrealized_pnl"] == 250.0
        assert aaa["market_value"] == 2750.0
        assert aaa["cost_basis"] == 2500.0


class TestGetUniverseSummary:
    def test_empty_db(self, db_session: Session):
        result = get_universe_summary(db_session)
        assert result["total"] == 0

    def test_counts(self, populated_session: Session):
        result = get_universe_summary(populated_session)
        assert result["ACTIVE"] == 2
        assert result["EXCLUDED"] == 1
        assert result["total"] == 3


class TestGetScoreHistory:
    def test_empty(self, db_session: Session):
        df = get_score_history(db_session, "NOPE")
        assert df.empty

    def test_returns_history(self, populated_session: Session):
        df = get_score_history(populated_session, "AAA")
        assert len(df) == 2


class TestGetRedFlagsSummary:
    def test_empty(self, db_session: Session):
        df = get_red_flags_summary(db_session)
        assert df.empty

    def test_returns_unresolved(self, populated_session: Session):
        df = get_red_flags_summary(populated_session)
        assert len(df) == 1
        assert df.iloc[0]["ticker"] == "CCC"


class TestGetTierDistribution:
    def test_empty(self, db_session: Session):
        df = get_tier_distribution(db_session)
        assert df.empty

    def test_counts_tiers(self, populated_session: Session):
        df = get_tier_distribution(populated_session)
        assert len(df) >= 2
        a_count = df[df["tier"] == "A"]["count"].values[0]
        assert a_count == 1
