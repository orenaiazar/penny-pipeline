"""Red flags and review queue tables.

Revision ID: 002
Revises: 001
Create Date: 2026-05-20
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "CREATE TYPE redflagtype AS ENUM "
        "('PUMP_AND_DUMP','PROMOTIONAL_CAMPAIGN','SHELL_COMPANY',"
        "'INSIDER_SELLING_CLUSTER','WASH_TRADING')"
    )
    op.execute(
        "CREATE TYPE redflagseverity AS ENUM ('LOW','MEDIUM','HIGH','CRITICAL')"
    )
    op.execute(
        "CREATE TYPE reviewstatus AS ENUM ('PENDING','APPROVED','REJECTED','ESCALATED')"
    )

    op.create_table(
        "red_flags",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("ticker", sa.String(10), nullable=False, index=True),
        sa.Column(
            "flag_type",
            sa.Enum(
                "PUMP_AND_DUMP",
                "PROMOTIONAL_CAMPAIGN",
                "SHELL_COMPANY",
                "INSIDER_SELLING_CLUSTER",
                "WASH_TRADING",
                name="redflagtype",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column(
            "severity",
            sa.Enum(
                "LOW", "MEDIUM", "HIGH", "CRITICAL",
                name="redflagseverity",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("evidence", sa.Text),
        sa.Column("auto_exclude", sa.Boolean, server_default="false"),
        sa.Column(
            "detected_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_red_flags_ticker_type", "red_flags", ["ticker", "flag_type"])
    op.create_index("ix_red_flags_severity", "red_flags", ["severity"])
    op.create_index("ix_red_flags_detected_at", "red_flags", ["detected_at"])

    op.create_table(
        "review_queue",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("red_flag_id", sa.Integer, nullable=False, index=True),
        sa.Column("ticker", sa.String(10), nullable=False, index=True),
        sa.Column(
            "flag_type",
            sa.Enum(
                "PUMP_AND_DUMP",
                "PROMOTIONAL_CAMPAIGN",
                "SHELL_COMPANY",
                "INSIDER_SELLING_CLUSTER",
                "WASH_TRADING",
                name="redflagtype",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "PENDING", "APPROVED", "REJECTED", "ESCALATED",
                name="reviewstatus",
                create_type=False,
            ),
            nullable=False,
            server_default="PENDING",
        ),
        sa.Column("reviewer_notes", sa.Text),
        sa.Column(
            "queued_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_review_queue_status", "review_queue", ["status"])
    op.create_index(
        "ix_review_queue_ticker_status", "review_queue", ["ticker", "status"]
    )


def downgrade() -> None:
    op.drop_table("review_queue")
    op.drop_table("red_flags")
    op.execute("DROP TYPE IF EXISTS reviewstatus")
    op.execute("DROP TYPE IF EXISTS redflagseverity")
    op.execute("DROP TYPE IF EXISTS redflagtype")
