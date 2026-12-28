"""one active dispute per transaction, enforced by the database

`disputes.active_transaction_id` holds the transaction id while a case is active and NULL once it is
finished (CLOSED or WITHDRAWN). A unique constraint on it means two submits racing each other can
never leave two active disputes on one payment. Existing rows are backfilled.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-29 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FINISHED = ("CLOSED", "WITHDRAWN")  # services/rules/eligibility.py FINISHED_STATES


def upgrade() -> None:
    with op.batch_alter_table("disputes", schema=None) as batch_op:
        batch_op.add_column(sa.Column("active_transaction_id", sa.Integer(), nullable=True))
    disputes = sa.table(
        "disputes",
        sa.column("id", sa.Integer),
        sa.column("transaction_id", sa.Integer),
        sa.column("state", sa.String),
        sa.column("active_transaction_id", sa.Integer),
    )
    op.execute(
        disputes.update()
        .where(disputes.c.state.not_in(FINISHED))
        .values(active_transaction_id=disputes.c.transaction_id)
    )
    with op.batch_alter_table("disputes", schema=None) as batch_op:
        batch_op.create_unique_constraint(
            "uq_disputes_one_active_per_txn", ["active_transaction_id"]
        )


def downgrade() -> None:
    with op.batch_alter_table("disputes", schema=None) as batch_op:
        batch_op.drop_constraint("uq_disputes_one_active_per_txn", type_="unique")
        batch_op.drop_column("active_transaction_id")
