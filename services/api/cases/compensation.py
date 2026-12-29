"""Late-case compensation: what one case is owed, read from the database.

The single place that gathers these facts, so payments, the hourly job and the screens agree.
The arithmetic is in services/rules/compensation.py; only services/payments posts the money.
"""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.api.enums import CreditStatus, CreditType, DisputeState
from services.api.models import Credit, Dispute
from services.rules.compensation import compensation_paise, late_days
from services.rules.config_loader import CompensationConfig

RESOLVED = (DisputeState.APPROVED, DisputeState.CLOSED)
_NEVER = (DisputeState.DECLINED, DisputeState.WITHDRAWN)


class CompensationStatus(StrEnum):
    ACCRUING = "ACCRUING"  # still open and late: paid only if the case is approved
    DUE = "DUE"  # the hourly job will pay it
    NEEDS_ANALYST = "NEEDS_ANALYST"  # above the automatic limit, or automatic resolution is off
    POSTING = "POSTING"  # started; the ledger has not confirmed it yet
    PAID = "PAID"


@dataclass(frozen=True)
class CompensationView:
    status: CompensationStatus
    late_days: int
    amount_paise: int


def refund_posted_on(session: Session, dispute: Dispute) -> date | None:
    """The day the customer's refund on this case was confirmed by the ledger."""
    return session.scalar(
        select(Credit.posted_on)
        .where(
            Credit.dispute_id == dispute.id,
            Credit.credit_type != CreditType.TAT_COMPENSATION,
            Credit.status == CreditStatus.POSTED,
            Credit.posted_on.is_not(None),
        )
        .order_by(Credit.posted_on.desc())
        .limit(1)
    )


def compensation_due_paise(session: Session, dispute: Dispute, config: CompensationConfig) -> int:
    """What an approved case is owed in total, whether or not it is already paid."""
    if dispute.state not in RESOLVED:
        return 0
    refunded_on = refund_posted_on(session, dispute)
    if refunded_on is None:
        return 0
    return compensation_paise(dispute.reason_code, dispute.tat_due_date, refunded_on, config)


def given_on_another_case(session: Session, dispute: Dispute) -> bool:
    """Compensation is paid once per payment, even if the payment is disputed again."""
    return (
        session.scalar(
            select(Credit.id)
            .join(Dispute, Credit.dispute_id == Dispute.id)
            .where(
                Dispute.transaction_id == dispute.transaction_id,
                Dispute.id != dispute.id,
                Credit.credit_type == CreditType.TAT_COMPENSATION,
            )
            .limit(1)
        )
        is not None
    )


def compensation_view(
    session: Session, dispute: Dispute, today: date, config: CompensationConfig, *, automatic: bool
) -> CompensationView | None:
    """Where this case's compensation stands, or None if there is none."""
    credit = session.scalar(
        select(Credit).where(
            Credit.dispute_id == dispute.id, Credit.credit_type == CreditType.TAT_COMPENSATION
        )
    )
    if credit is not None:
        paid = credit.status is CreditStatus.POSTED
        status = CompensationStatus.PAID if paid else CompensationStatus.POSTING
        return CompensationView(
            status, credit.amount_paise // config.per_day_paise, credit.amount_paise
        )
    if dispute.state in _NEVER or given_on_another_case(session, dispute):
        return None
    if dispute.state not in RESOLVED:
        amount = compensation_paise(dispute.reason_code, dispute.tat_due_date, today, config)
        if amount == 0:
            return None
        days = late_days(dispute.tat_due_date, today)
        return CompensationView(CompensationStatus.ACCRUING, days, amount)
    amount = compensation_due_paise(session, dispute, config)
    if amount == 0:
        return None
    needs_analyst = not automatic or amount > config.max_auto_per_case_paise
    status = CompensationStatus.NEEDS_ANALYST if needs_analyst else CompensationStatus.DUE
    return CompensationView(status, amount // config.per_day_paise, amount)


def unpaid_cases(session: Session, config: CompensationConfig) -> list[Dispute]:
    """Approved late cases whose compensation is not posted yet, oldest first."""
    paid = select(Credit.dispute_id).where(
        Credit.credit_type == CreditType.TAT_COMPENSATION, Credit.status == CreditStatus.POSTED
    )
    rows = session.scalars(
        select(Dispute)
        .join(Credit, Credit.dispute_id == Dispute.id)
        .where(
            Dispute.state.in_(RESOLVED),
            Dispute.reason_code.in_(config.reason_codes),
            Dispute.id.not_in(paid),
            Credit.credit_type != CreditType.TAT_COMPENSATION,
            Credit.status == CreditStatus.POSTED,
            Credit.posted_on > Dispute.tat_due_date,
        )
        .order_by(Dispute.id)
    ).unique()
    return [d for d in rows if not given_on_another_case(session, d)]
