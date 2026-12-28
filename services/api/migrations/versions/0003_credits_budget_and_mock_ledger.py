"""credits, daily auto-credit budget, mock ledger postings, dispute submitted_on

- `credits`: every credit payments has started or posted; one per case + credit type (unique key).
- `auto_credit_budget_days`: Tier 0 money used per business day (the daily budget).
- `mock_ledger_postings`: what the MOCK card ledger and core banking recorded.
- `disputes.submitted_on`: the business date a case was filed, for daily counts. Existing rows get
  the date of their created_at.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-03 10:00:00
"""

from collections.abc import Sequence
from datetime import date, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _enum(name: str, *values: str) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=True, length=32)


ACTOR_TYPES = ("MEMBER", "AGENT", "RULES", "HUMAN", "SYSTEM")
LEDGERS = ("CARD", "CBS")


def upgrade() -> None:
    op.create_table(
        "credits",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=64), nullable=False),
        sa.Column("dispute_id", sa.Integer(), nullable=False),
        sa.Column(
            "credit_type",
            _enum("credit_type", "INSTANT", "DISPUTE_APPROVED", "TAT_COMPENSATION"),
            nullable=False,
        ),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("status", _enum("credit_status", "PENDING", "POSTED"), nullable=False),
        sa.Column("ledger", _enum("ledger", *LEDGERS), nullable=False),
        sa.Column("ledger_reference", sa.String(length=32), nullable=True),
        sa.Column("requested_by_type", _enum("actor_type", *ACTOR_TYPES), nullable=False),
        sa.Column("requested_by", sa.String(length=60), nullable=False),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("amount_paise > 0", name="ck_credit_amount_positive"),
        sa.ForeignKeyConstraint(["dispute_id"], ["disputes.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key", name="uq_credits_idempotency_key"),
    )
    op.create_index("ix_credits_dispute_id", "credits", ["dispute_id"])
    op.create_index("ix_credits_business_date", "credits", ["business_date"])

    op.create_table(
        "auto_credit_budget_days",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("used_paise", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("used_paise >= 0", name="ck_budget_used_nonneg"),
        sa.PrimaryKeyConstraint("day"),
    )

    op.create_table(
        "mock_ledger_postings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("ledger", _enum("ledger", *LEDGERS), nullable=False),
        sa.Column("idempotency_key", sa.String(length=64), nullable=False),
        sa.Column("reference", sa.String(length=32), nullable=False),
        sa.Column("case_id", sa.String(length=24), nullable=False),
        sa.Column("transaction_id", sa.Integer(), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount_paise > 0", name="ck_posting_amount_positive"),
        sa.ForeignKeyConstraint(["transaction_id"], ["transactions.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key", name="uq_posting_idempotency_key"),
        sa.UniqueConstraint("reference", name="uq_posting_reference"),
    )
    op.create_index("ix_mock_ledger_postings_case_id", "mock_ledger_postings", ["case_id"])

    _add_submitted_on()


def _add_submitted_on() -> None:
    with op.batch_alter_table("disputes", schema=None) as batch_op:
        batch_op.add_column(sa.Column("submitted_on", sa.Date(), nullable=True))

    # Backfill in Python: date functions differ between SQLite and Postgres.
    disputes = sa.table(
        "disputes",
        sa.column("id", sa.Integer()),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("submitted_on", sa.Date()),
    )
    conn = op.get_bind()
    for row in conn.execute(sa.select(disputes.c.id, disputes.c.created_at)).all():
        conn.execute(
            disputes.update()
            .where(disputes.c.id == row.id)
            .values(submitted_on=_as_date(row.created_at))
        )

    with op.batch_alter_table("disputes", schema=None) as batch_op:
        batch_op.alter_column("submitted_on", existing_type=sa.Date(), nullable=False)
        batch_op.create_index("ix_disputes_submitted_on", ["submitted_on"])


def _as_date(value: datetime | str) -> date:
    if isinstance(value, str):  # SQLite may hand back text
        value = datetime.fromisoformat(value)
    return value.date()


def downgrade() -> None:
    with op.batch_alter_table("disputes", schema=None) as batch_op:
        batch_op.drop_index("ix_disputes_submitted_on")
        batch_op.drop_column("submitted_on")
    op.drop_index("ix_mock_ledger_postings_case_id", table_name="mock_ledger_postings")
    op.drop_table("mock_ledger_postings")
    op.drop_table("auto_credit_budget_days")
    op.drop_index("ix_credits_business_date", table_name="credits")
    op.drop_index("ix_credits_dispute_id", table_name="credits")
    op.drop_table("credits")
