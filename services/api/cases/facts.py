"""Gather the facts the tiering rules need for one case, from the database.

The rule functions themselves are pure (services/rules); this is the one place that reads their
inputs, so triage and payments always see the same numbers.
"""

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from services.api.enums import ActorType, CreditType
from services.api.models import (
    AuditEvent,
    AutoCreditBudgetDay,
    Credit,
    Dispute,
    Member,
    Transaction,
)
from services.rules.tiering import (
    AgentOutcome,
    AgentRecommendation,
    AutoCredit,
    Signal,
    TriageFacts,
)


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
        signals=mentions_on_record(session, dispute),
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


# --- the agent's recommendation, rebuilt from the audit log --------------------


def tier1_confidence(classifier_confidence: float, evidence_complete: bool) -> float:
    """Confidence for a Tier 1 decision. The classifier reads the member's own words, so its number
    can only pull confidence down (send the case to a human), never push it up: without bank
    records that back the member, confidence is 0 whatever the model says."""
    evidence_confidence = 1.0 if evidence_complete else 0.0
    return min(max(classifier_confidence, 0.0), evidence_confidence)


def recommendation_on_record(session: Session, dispute: Dispute) -> AgentRecommendation:
    """What the agent recommended, from the append-only audit log, never from a request body:
    the latest classification, the latest bank-records check and the agent's recommendation."""
    classified = _latest_outputs(session, dispute.case_id, "CASE_CLASSIFIED")
    evidence = _latest_outputs(session, dispute.case_id, "EVIDENCE_CHECKED", ActorType.AGENT)
    recommended = _latest_outputs(
        session, dispute.case_id, "AGENT_RECOMMENDED_APPROVE", ActorType.AGENT
    )
    complete = bool(evidence and evidence.get("complete"))
    confidence = tier1_confidence(float((classified or {}).get("confidence", 0.0)), complete)
    outcome = AgentOutcome.APPROVE if recommended is not None else AgentOutcome.DECLINE
    return AgentRecommendation(outcome, confidence, complete, mentions_on_record(session, dispute))


def mentions_on_record(session: Session, dispute: Dispute) -> frozenset[Signal]:
    """Sensitive mentions in the latest classification, so payments refuses an automatic credit on
    such a case even if its tier were wrong. Classifications before classify_v2 have none."""
    classified = _latest_outputs(session, dispute.case_id, "CASE_CLASSIFIED")
    return frozenset(Signal(m) for m in (classified or {}).get("mentions", []))


def _latest_outputs(
    session: Session, case_id: str, action: str, actor: ActorType | None = None
) -> dict | None:
    query = select(AuditEvent.outputs).where(
        AuditEvent.case_id == case_id, AuditEvent.action == action
    )
    if actor is not None:
        query = query.where(AuditEvent.actor_type == actor)
    return session.scalar(query.order_by(AuditEvent.id.desc()).limit(1))
