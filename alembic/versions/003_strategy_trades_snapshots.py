"""Strategy trades and snapshots tables.

Revision ID: 003
Revises: 002
Create Date: 2026-05-22
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "CREATE TYPE tradingstrategy AS ENUM "
        "('OPTIONS_PREMIUM', 'TREND_FOLLOWING', 'MEAN_REVERSION')"
    )
    op.execute("CREATE TYPE tradeside AS ENUM ('BUY', 'SELL')")

    op.create_table(
        "strategy_trades",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column(
            "strategy",
            sa.Enum(
                "OPTIONS_PREMIUM",
                "TREND_FOLLOWING",
                "MEAN_REVERSION",
                name="tradingstrategy",
            ),
            nullable=False,
        ),
        sa.Column("ticker", sa.String(10), nullable=False),
        sa.Column(
            "side",
            sa.Enum("BUY", "SELL", name="tradeside"),
            nullable=False,
        ),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("signal_price", sa.Numeric(10, 4), nullable=False),
        sa.Column("fill_price", sa.Numeric(10, 4), nullable=False),
        sa.Column("slippage_bps", sa.Numeric(8, 2), nullable=True),
        sa.Column("signal_score", sa.Numeric(5, 2), nullable=True),
        sa.Column("realized_pnl", sa.Numeric(18, 2), nullable=True),
        sa.Column("commission", sa.Numeric(10, 2), nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_strategy_trades_ticker", "strategy_trades", ["ticker"])
    op.create_index(
        "ix_strategy_trades_strategy_executed",
        "strategy_trades",
        ["strategy", "executed_at"],
    )
    op.create_index(
        "ix_strategy_trades_ticker_executed",
        "strategy_trades",
        ["ticker", "executed_at"],
    )

    op.create_table(
        "strategy_snapshots",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column(
            "strategy",
            sa.Enum(
                "OPTIONS_PREMIUM",
                "TREND_FOLLOWING",
                "MEAN_REVERSION",
                name="tradingstrategy",
            ),
            nullable=False,
        ),
        sa.Column("snapshot_date", sa.Date(), nullable=False),
        sa.Column(
            "cumulative_pnl", sa.Numeric(18, 2), nullable=False, server_default="0"
        ),
        sa.Column("daily_pnl", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("sharpe_ratio", sa.Numeric(8, 4), nullable=True),
        sa.Column("max_drawdown_pct", sa.Numeric(8, 4), nullable=True),
        sa.Column("current_drawdown_pct", sa.Numeric(8, 4), nullable=True),
        sa.Column("win_rate", sa.Numeric(5, 2), nullable=True),
        sa.Column("trade_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("winning_trades", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("losing_trades", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("avg_win", sa.Numeric(18, 2), nullable=True),
        sa.Column("avg_loss", sa.Numeric(18, 2), nullable=True),
        sa.Column("target_allocation_pct", sa.Numeric(5, 2), nullable=True),
        sa.Column("actual_allocation_pct", sa.Numeric(5, 2), nullable=True),
        sa.Column("nav", sa.Numeric(18, 2), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_strategy_snapshots_strategy", "strategy_snapshots", ["strategy"]
    )
    op.create_index(
        "ix_strategy_snapshots_strategy_date",
        "strategy_snapshots",
        ["strategy", "snapshot_date"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_table("strategy_snapshots")
    op.drop_table("strategy_trades")
    op.execute("DROP TYPE IF EXISTS tradingstrategy")
    op.execute("DROP TYPE IF EXISTS tradeside")
