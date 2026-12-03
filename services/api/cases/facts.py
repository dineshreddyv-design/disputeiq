"""Gather the facts the tiering rules need for one case, from the database.

The rule functions themselves are pure (services/rules); this is the one place that reads their
inputs, so triage and payments always see the same numbers.
"""

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from services.api.enums import CreditType
from services.api.models import AutoCreditBudgetDay, Credit, Dispute, Member, Transaction
from services.rules.tiering import AutoCredit, TriageFacts


def triage_facts(session: Session, dispute: Dispute, today: date) -> TriageFacts:
    txn = session.get(Transaction, dispute.transaction_id)
    member = session.get(Member, dispute.member_id)
    if txn is None or member is None:
        raise LookupError(f"{dispute.case_id}: transaction or member missing")
    return TriageFacts(
        today=today,
        amount_paise=dispute.disputed_amount_paise,
        reason_code=dispute.reason_code,
        merchant_id=txn.merchant_id,
        account_opened_on=member.account_opened_on,
        member_fraud_flag=member.fraud_flag,
        prior_auto_credits=prior_auto_credits(session, dispute),
        prior_dispute_dates=_prior_dispute_dates(session, dispute),
        merchant_disputes_today=merchant_disputes_on(session, txn.merchant_id, today),
        auto_credit_used_today_paise=auto_credit_used_on(session, today),
    )


def prior_auto_credits(session: Session, dispute: Dispute) -> tuple[AutoCredit, ...]:
    """Instant credits to this member on other cases (posted or in flight)."""
    rows = session.execute(
        select(Credit.business_date, Credit.amount_paise, Transaction.merchant_id)
        .join(Dispute, Credit.dispute_id == Dispute.id)
        .join(Transaction, Dispute.transaction_id == Transaction.id)
        .where(
            Dispute.member_id == dispute.member_id,
            Dispute.id != dispute.id,
            Credit.credit_type == CreditType.INSTANT,
        )
    ).all()
    return tuple(AutoCredit(r.business_date, r.amount_paise, r.merchant_id) for r in rows)


def _prior_dispute_dates(session: Session, dispute: Dispute) -> tuple[date, ...]:
    return tuple(
        session.scalars(
            select(Dispute.submitted_on).where(
                Dispute.member_id == dispute.member_id, Dispute.id < dispute.id  # filed earlier
            )
        )
    )


def merchant_disputes_on(session: Session, merchant_id: int, day: date) -> int:
    """Disputes filed against this merchant on this day, all members (the merchant guard)."""
    return (
        session.scalar(
            select(func.count(Dispute.id))
            .join(Transaction, Dispute.transaction_id == Transaction.id)
            .where(Transaction.merchant_id == merchant_id, Dispute.submitted_on == day)
        )
        or 0
    )


def auto_credit_used_on(session: Session, day: date) -> int:
    return (
        session.scalar(select(AutoCreditBudgetDay.used_paise).where(AutoCreditBudgetDay.day == day))
        or 0
    )
