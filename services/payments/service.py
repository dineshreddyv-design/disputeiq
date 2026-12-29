"""request_credit: the ONLY way money reaches a member (CLAUDE.md rules 1 and 2).

1. Same key seen before (key = "<case_id>:<credit_type>")? Return that credit; never post twice.
   If it is still PENDING (an earlier try lost the ledger's answer), finish posting it.
2. Gather fresh facts and run the credit rules (services/rules/credits.py). Any blocker: refuse,
   post nothing, audit the reasons.
3. Save the credit as PENDING and, for automatic money (an instant credit, or late-case
   compensation asked for by the deadline job), take that day's budget, in one
   transaction. The unique key means a racing duplicate fails here and is treated as a retry.
4. Post to the mock ledger with the same key, then mark the credit POSTED. If the ledger does not
   answer, the credit stays PENDING and a retry completes it: the ledger also refuses a key twice.

Every request, refusal, ledger failure and posting writes an audit event.
"""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from services.api.audit import record_event
from services.api.cases.compensation import compensation_due_paise, given_on_another_case
from services.api.cases.facts import recommendation_on_record, triage_facts
from services.api.enums import ActorType, CreditStatus, CreditType
from services.api.locks import lock_member
from services.api.models import AutoCreditBudgetDay, Credit, Dispute, Instrument, Transaction
from services.payments.ledger_client import LedgerClient, LedgerError, ledger_for
from services.rules.config_loader import CompensationConfig, TierConfig
from services.rules.credits import CreditFacts, credit_blockers
from services.rules.tiering import AgentRecommendation

PAYMENTS_ACTOR = "payments"


class Outcome(StrEnum):
    POSTED = "POSTED"  # the ledger confirmed the credit
    PENDING = "PENDING"  # accepted, but the ledger has not confirmed yet: retry to finish
    REFUSED = "REFUSED"  # nothing posted; see reasons


@dataclass(frozen=True)
class CreditRequest:
    case_id: str
    credit_type: CreditType
    amount_paise: int
    requested_by_type: ActorType
    requested_by: str  # e.g. "rules", "agent:resolver-v1", "analyst:a.rao"
    recommendation: AgentRecommendation | None = None  # agent requests
    approvers: tuple[str, ...] = field(default_factory=tuple)  # human requests (maker-checker)
    rationale: str | None = None


@dataclass(frozen=True)
class CreditResult:
    outcome: Outcome
    case_id: str
    credit_type: CreditType
    amount_paise: int
    idempotency_key: str
    reasons: tuple[str, ...] = ()
    ledger_reference: str | None = None
    replayed: bool = False  # True when an earlier request with this key is returned


class _BudgetExhaustedError(Exception):
    pass


def credit_key(case_id: str, credit_type: CreditType) -> str:
    return f"{case_id}:{credit_type.value}"


def request_credit(
    session: Session,
    req: CreditRequest,
    *,
    today: date,
    config: TierConfig,
    ledger: LedgerClient,
    compensation: CompensationConfig | None = None,
) -> CreditResult:
    key = credit_key(req.case_id, req.credit_type)
    if _takes_budget(req):
        _ensure_budget_row(session, today)

    member_id = session.scalar(select(Dispute.member_id).where(Dispute.case_id == req.case_id))
    if member_id is None:
        return _refuse(session, req, key, ("CASE_NOT_FOUND",))
    # One credit decision per member at a time: velocity counts, the case state and an
    # in-progress withdrawal are all read after this, and stay true until we commit.
    lock_member(session, member_id)
    session.expire_all()
    dispute = session.scalar(select(Dispute).where(Dispute.case_id == req.case_id))

    existing = _credit_by_key(session, key)
    if existing is not None:
        return _resume(session, req, dispute, existing, ledger, today)

    reasons = credit_blockers(
        _facts(session, req, dispute, today, compensation), config, compensation
    )
    if reasons:
        return _refuse(session, req, key, reasons)

    try:
        credit = _start(session, req, dispute, key, today, config, compensation)
    except _BudgetExhaustedError:
        session.rollback()
        instant = req.credit_type is CreditType.INSTANT
        reason = "TIER0" if instant else "COMPENSATION"
        return _refuse(session, req, key, (f"{reason}_DAILY_BUDGET_EXHAUSTED",))
    except IntegrityError:  # a duplicate request won the race: treat this one as its retry
        session.rollback()
        existing = _credit_by_key(session, key)
        if existing is None:
            raise
        return _resume(session, req, dispute, existing, ledger, today)
    return _post(session, dispute, credit, ledger, today, replayed=False)


# --- facts and checks ---------------------------------------------------------


def _facts(
    session: Session,
    req: CreditRequest,
    dispute: Dispute,
    today: date,
    compensation: CompensationConfig | None,
) -> CreditFacts:
    approvers = req.approvers
    if req.requested_by_type is ActorType.HUMAN:
        approvers = (req.requested_by, *req.approvers)
    return CreditFacts(
        credit_type=req.credit_type,
        requested_by_type=req.requested_by_type,
        amount_paise=req.amount_paise,
        case_state=dispute.state,
        case_tier=dispute.tier,
        reason_code=dispute.reason_code,
        disputed_amount_paise=dispute.disputed_amount_paise,
        already_credited_paise=_credited_or_pending(session, dispute),
        triage=triage_facts(session, dispute, today),
        # Never trust the caller's version: rebuild it from the audit log.
        recommendation=(
            recommendation_on_record(session, dispute)
            if req.requested_by_type is ActorType.AGENT
            else None
        ),
        approvers=approvers,
        compensation_due_paise=(
            compensation_due_paise(session, dispute, compensation) if compensation else 0
        ),
        compensation_already_given=given_on_another_case(session, dispute),
    )


def _credited_or_pending(session: Session, dispute: Dispute) -> int:
    """Refunds on every dispute about the same payment (posted or in flight), not just this case,
    so filing again after a withdrawal can never pay the same payment twice. Late-case compensation
    comes on top of the refund, so it is not counted."""
    total = session.scalar(
        select(func.sum(Credit.amount_paise))
        .join(Dispute, Credit.dispute_id == Dispute.id)
        .where(
            Dispute.transaction_id == dispute.transaction_id,
            Credit.credit_type != CreditType.TAT_COMPENSATION,
        )
    )
    return int(total or 0)


def _credit_by_key(session: Session, key: str) -> Credit | None:
    return session.scalar(select(Credit).where(Credit.idempotency_key == key))


# --- daily budget -------------------------------------------------------------


def _takes_budget(req: CreditRequest) -> bool:
    """Money nobody approved by hand: instant credits, and compensation the job asks for."""
    if req.credit_type is CreditType.TAT_COMPENSATION:
        return req.requested_by_type is not ActorType.HUMAN
    return req.credit_type is CreditType.INSTANT


def _ensure_budget_row(session: Session, day: date) -> None:
    """Create today's budget row on its own, so taking the budget is a single UPDATE."""
    if session.get(AutoCreditBudgetDay, day) is not None:
        return
    session.add(AutoCreditBudgetDay(day=day, used_paise=0))
    try:
        session.commit()
    except IntegrityError:  # another request created it first
        session.rollback()


def _take_budget(
    session: Session, credit_type: CreditType, day: date, amount: int, limit: int
) -> None:
    """Add `amount` to today's total only if it stays within the limit (one atomic UPDATE).
    Compensation and instant credits each have their own total."""
    used = (
        AutoCreditBudgetDay.compensation_used_paise
        if credit_type is CreditType.TAT_COMPENSATION
        else AutoCreditBudgetDay.used_paise
    )
    result = session.execute(
        update(AutoCreditBudgetDay)
        .where(
            AutoCreditBudgetDay.day == day,
            used + amount <= limit,
        )
        .values({used: used + amount})
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        raise _BudgetExhaustedError


# --- start, resume, post ------------------------------------------------------


def _start(
    session: Session,
    req: CreditRequest,
    dispute: Dispute,
    key: str,
    today: date,
    config: TierConfig,
    compensation: CompensationConfig | None,
) -> Credit:
    instrument_type = session.scalar(
        select(Instrument.type)
        .join(Transaction, Transaction.instrument_id == Instrument.id)
        .where(Transaction.id == dispute.transaction_id)
    )
    credit = Credit(
        idempotency_key=key,
        dispute_id=dispute.id,
        credit_type=req.credit_type,
        amount_paise=req.amount_paise,
        status=CreditStatus.PENDING,
        ledger=ledger_for(instrument_type),
        requested_by_type=req.requested_by_type,
        requested_by=req.requested_by,
        business_date=today,
    )
    session.add(credit)
    if _takes_budget(req):
        limit = config.tier0.daily_budget_paise
        if req.credit_type is CreditType.TAT_COMPENSATION:
            limit = compensation.daily_budget_paise if compensation else 0
        _take_budget(session, req.credit_type, today, req.amount_paise, limit)
    _audit(session, req, "CREDIT_REQUESTED", inputs=_request_inputs(req, key))
    session.commit()
    return credit


def _resume(
    session: Session,
    req: CreditRequest,
    dispute: Dispute,
    credit: Credit,
    ledger: LedgerClient,
    today: date,
) -> CreditResult:
    if credit.amount_paise != req.amount_paise:
        return _refuse(session, req, credit.idempotency_key, ("IDEMPOTENCY_KEY_REUSED",))
    _audit(
        session,
        req,
        "CREDIT_REQUEST_REPEATED",
        inputs=_request_inputs(req, credit.idempotency_key),
        outputs={"status": credit.status.value, "ledger_reference": credit.ledger_reference},
        rationale="Same case and credit type as an earlier request: no new credit",
    )
    session.commit()
    if credit.status is CreditStatus.POSTED:
        return _result(credit, dispute, Outcome.POSTED, replayed=True)
    return _post(session, dispute, credit, ledger, today, replayed=True)


def _post(
    session: Session,
    dispute: Dispute,
    credit: Credit,
    ledger: LedgerClient,
    today: date,
    *,
    replayed: bool,
) -> CreditResult:
    try:
        posting = ledger.post_credit(
            credit.ledger,
            idempotency_key=credit.idempotency_key,
            case_id=dispute.case_id,
            transaction_id=dispute.transaction_id,
            amount_paise=credit.amount_paise,
        )
    except LedgerError as exc:
        _system_event(session, dispute, "CREDIT_POST_FAILED", credit, {"error": str(exc)})
        session.commit()
        return _result(credit, dispute, Outcome.PENDING, replayed, reasons=("LEDGER_UNAVAILABLE",))

    credit.status = CreditStatus.POSTED
    credit.ledger_reference = posting.reference
    credit.posted_at = datetime.now(UTC)
    credit.posted_on = today
    if credit.credit_type is not CreditType.TAT_COMPENSATION:  # the refund only, not extras
        dispute.credited_amount_paise += credit.amount_paise
    _system_event(
        session,
        dispute,
        "CREDIT_POSTED",
        credit,
        {"ledger_reference": posting.reference, "ledger_replayed": posting.replayed},
    )
    session.commit()
    return _result(credit, dispute, Outcome.POSTED, replayed)


def _refuse(
    session: Session, req: CreditRequest, key: str, reasons: tuple[str, ...]
) -> CreditResult:
    _audit(session, req, "CREDIT_REQUESTED", inputs=_request_inputs(req, key))
    record_event(
        session,
        case_id=req.case_id[:24],
        actor_type=ActorType.SYSTEM,
        actor_id=PAYMENTS_ACTOR,
        action="CREDIT_REFUSED",
        inputs={"idempotency_key": key},
        outputs={"reasons": list(reasons), "amount_posted_paise": 0},
        rationale="Credit rules refused the request; nothing was posted",
    )
    session.commit()
    return CreditResult(
        outcome=Outcome.REFUSED,
        case_id=req.case_id,
        credit_type=req.credit_type,
        amount_paise=req.amount_paise,
        idempotency_key=key,
        reasons=reasons,
    )


# --- audit and results --------------------------------------------------------


def _request_inputs(req: CreditRequest, key: str) -> dict[str, Any]:
    inputs: dict[str, Any] = {
        "credit_type": req.credit_type.value,
        "amount_paise": req.amount_paise,
        "idempotency_key": key,
    }
    if req.approvers:
        inputs["approvers"] = list(req.approvers)
    if req.recommendation is not None:
        rec = req.recommendation
        inputs["recommendation"] = {
            "outcome": rec.outcome.value,
            "confidence": rec.confidence,
            "evidence_complete": rec.evidence_complete,
            "signals": sorted(s.value for s in rec.signals),
        }
    return inputs


def _audit(
    session: Session,
    req: CreditRequest,
    action: str,
    *,
    inputs: dict[str, Any],
    outputs: dict[str, Any] | None = None,
    rationale: str | None = None,
) -> None:
    record_event(
        session,
        case_id=req.case_id[:24],
        actor_type=req.requested_by_type,
        actor_id=req.requested_by[:60],
        action=action,
        inputs=inputs,
        outputs=outputs,
        rationale=rationale or req.rationale,
    )


def _system_event(
    session: Session, dispute: Dispute, action: str, credit: Credit, outputs: dict[str, Any]
) -> None:
    record_event(
        session,
        case_id=dispute.case_id,
        actor_type=ActorType.SYSTEM,
        actor_id=PAYMENTS_ACTOR,
        action=action,
        inputs={
            "idempotency_key": credit.idempotency_key,
            "ledger": credit.ledger.value,
            "amount_paise": credit.amount_paise,
        },
        outputs=outputs,
    )


def _result(
    credit: Credit,
    dispute: Dispute,
    outcome: Outcome,
    replayed: bool,
    reasons: tuple[str, ...] = (),
) -> CreditResult:
    return CreditResult(
        outcome=outcome,
        case_id=dispute.case_id,
        credit_type=credit.credit_type,
        amount_paise=credit.amount_paise,
        idempotency_key=credit.idempotency_key,
        reasons=reasons,
        ledger_reference=credit.ledger_reference,
        replayed=replayed,
    )
