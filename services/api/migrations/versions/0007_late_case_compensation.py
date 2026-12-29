"""late-case compensation

- credits.posted_on: the business date the ledger confirmed a credit (late days are counted to it).
- auto_credit_budget_days.compensation_used_paise: automatic compensation paid that day.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-29 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("credits", sa.Column("posted_on", sa.Date(), nullable=True))
    op.execute("UPDATE credits SET posted_on = business_date WHERE status = 'POSTED'")
    op.add_column(
        "auto_credit_budget_days",
        sa.Column("compensation_used_paise", sa.BigInteger(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    with op.batch_alter_table("auto_credit_budget_days") as batch:
        batch.drop_column("compensation_used_paise")
    with op.batch_alter_table("credits") as batch:
        batch.drop_column("posted_on")
