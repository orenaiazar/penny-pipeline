"""Initial schema — stocks, scores, sec_filings, alerts, positions.

Revision ID: 001
Revises:
Create Date: 2026-05-19
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "stocks",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("ticker", sa.String(10), unique=True, nullable=False, index=True),
        sa.Column("company_name", sa.String(255), nullable=False),
        sa.Column("cik", sa.String(20), nullable=True, index=True),
        sa.Column(
            "exchange",
            sa.Enum("NYSE", "NASDAQ", "NYSE_AMERICAN", "OTC", name="exchange"),
            nullable=False,
        ),
        sa.Column("market_cap", sa.Numeric(18, 2)),
        sa.Column("last_price", sa.Numeric(10, 4)),
        sa.Column("avg_daily_volume", sa.Integer),
        sa.Column("bid_ask_spread_pct", sa.Numeric(6, 4)),
        sa.Column(
            "status",
            sa.Enum("ACTIVE", "EXCLUDED", "WATCHLIST", name="universestatus"),
            nullable=False,
            server_default="ACTIVE",
        ),
        sa.Column("exclusion_reason", sa.Text),
        sa.Column("sec_filing_count", sa.Integer, server_default="0"),
        sa.Column(
            "last_updated",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_stocks_exchange_status", "stocks", ["exchange", "status"])
    op.create_index("ix_stocks_price_cap", "stocks", ["last_price", "market_cap"])

    op.create_table(
        "scores",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("ticker", sa.String(10), nullable=False, index=True),
        sa.Column("scored_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fundamental_score", sa.Numeric(5, 2)),
        sa.Column("technical_score", sa.Numeric(5, 2)),
        sa.Column("catalyst_score", sa.Numeric(5, 2)),
        sa.Column("risk_score", sa.Numeric(5, 2)),
        sa.Column("composite_score", sa.Numeric(5, 2)),
        sa.Column(
            "confidence_tier",
            sa.Enum("A", "B", "C", "D", name="confidencetier"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_scores_ticker_scored_at", "scores", ["ticker", "scored_at"])

    op.create_table(
        "sec_filings",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("ticker", sa.String(10), nullable=False, index=True),
        sa.Column("cik", sa.String(20), nullable=False, index=True),
        sa.Column(
            "accession_number", sa.String(30), unique=True, nullable=False
        ),
        sa.Column(
            "filing_type",
            sa.Enum(
                "10-K", "10-Q", "8-K", "4", "13-F", "S-1", "S-3",
                name="filingtype",
            ),
            nullable=False,
        ),
        sa.Column("filing_date", sa.Date, nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True)),
        sa.Column("filing_url", sa.Text, nullable=False),
        sa.Column("description", sa.Text),
        sa.Column("parsed", sa.Boolean, server_default="false"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_filings_ticker_type_date",
        "sec_filings",
        ["ticker", "filing_type", "filing_date"],
    )

    op.create_table(
        "alerts",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("alert_type", sa.String(50), nullable=False),
        sa.Column(
            "severity",
            sa.Enum("INFO", "WARNING", "CRITICAL", name="alertseverity"),
            nullable=False,
        ),
        sa.Column("ticker", sa.String(10), index=True),
        sa.Column("message", sa.Text, nullable=False),
        sa.Column("acknowledged", sa.Boolean, server_default="false"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_alerts_severity_ack", "alerts", ["severity", "acknowledged"]
    )

    op.create_table(
        "positions",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("ticker", sa.String(10), nullable=False, index=True),
        sa.Column("quantity", sa.Integer, nullable=False, server_default="0"),
        sa.Column("avg_entry_price", sa.Numeric(10, 4)),
        sa.Column("current_price", sa.Numeric(10, 4)),
        sa.Column("unrealized_pnl", sa.Numeric(18, 2)),
        sa.Column("opened_at", sa.DateTime(timezone=True)),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
    )


def downgrade() -> None:
    op.drop_table("positions")
    op.drop_table("alerts")
    op.drop_table("sec_filings")
    op.drop_table("scores")
    op.drop_table("stocks")
    op.execute("DROP TYPE IF EXISTS exchange")
    op.execute("DROP TYPE IF EXISTS universestatus")
    op.execute("DROP TYPE IF EXISTS confidencetier")
    op.execute("DROP TYPE IF EXISTS filingtype")
    op.execute("DROP TYPE IF EXISTS alertseverity")
