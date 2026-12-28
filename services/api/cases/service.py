"""Case logic with no HTTP in it: submit, list, view and withdraw. The router calls these.

Every write goes through here so the same checks and audit events apply wherever a case is created.
"""

import re
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from services.api.audit import record_event
from services.api.cases.attachments import (
    AttachmentError,
    CheckedFile,
    UploadedFile,
    check_files,
)
from services.api.cases.state_machine import DECIDED_STATES, can_transition, move_case
from services.api.enums import ActorType, DisputeState, ReasonCode
from services.api.locks import lock_member
from services.api.models import Attachment, AuditEvent, Credit, Dispute, Instrument, Transaction
from services.masking import mask_card_numbers
from services.rules.config_loader import DisputeFormConfig, EligibilityConfig, TatConfig
from services.rules.eligibility import Eligibility, TxnFacts, decide_eligibility, is_active_case
from services.rules.tat import tat_due_date

CASE_PREFIX = "DSP"
_CASE_NUMBER = re.compile(rf"^{CASE_PREFIX}-(\d{{4}})-(\d{{6}})$")


class CaseError(Exception):
    """A request the rules refuse. `code` is stable and machine-readable for the UI."""

    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


@dataclass(frozen=True)
class SubmitRequest:
    member_id: int
    transaction_id: int
    reason_code: ReasonCode
    description: str
    idempotency_key: str
    disputed_amount_paise: int | None = None  # None = the full transaction amount
    attachments: tuple[UploadedFile, ...] = ()


@dataclass(frozen=True)
class SubmitResult:
    dispute: Dispute
    created: bool  # False when an earlier submit with the same key is returned


def member_actor(member_id: int) -> str:
    return f"member:{member_id}"


# --- submit -------------------------------------------------------------------


def submit_dispute(
    session: Session,
    req: SubmitRequest,
    today: date,
    eligibility: EligibilityConfig,
    tat: TatConfig,
    form: DisputeFormConfig,
) -> SubmitResult:
    """Create a case in SUBMITTED, or return the existing one for a repeated idempotency key."""
    earlier = _by_idempotency_key(session, req.idempotency_key)
    if earlier is not None:
        return SubmitResult(_same_request_or_refuse(earlier, req), created=False)

    description = _checked_description(req.description, form)
    txn = _member_transaction(session, req.member_id, req.transaction_id)
    _refuse_if_not_eligible(session, txn, today, eligibility)
    amount = _disputed_amount(req.disputed_amount_paise, txn.amount_paise)
    files = _checked_files(req.attachments, form)

    for _attempt in range(CASE_ID_ATTEMPTS):
        dispute = _new_case(session, req, txn, today, tat, amount, description, files)
        try:
            session.commit()
            return SubmitResult(dispute, created=True)
        except IntegrityError:
            session.rollback()
            # Another submit won a race. Which unique rule did we hit?
            earlier = _by_idempotency_key(session, req.idempotency_key)
            if earlier is not None:  # the same submit, sent twice: return the first one
                return SubmitResult(_same_request_or_refuse(earlier, req), created=False)
            if _active_case_on(session, req.transaction_id) is not None:  # another open dispute
                raise CaseError(
                    "NOT_ELIGIBLE_DISPUTE_OPEN", _NOT_ELIGIBLE[Eligibility.DISPUTE_OPEN]
                ) from None
            # Otherwise two cases took the same case number: try again with the next one.
    raise CaseError("BUSY", "Many disputes are being filed right now. Please try again.", 503)


CASE_ID_ATTEMPTS = 5


def _new_case(
    session: Session,
    req: SubmitRequest,
    txn: Transaction,
    today: date,
    tat: TatConfig,
    amount: int,
    description: str,
    files: list[CheckedFile],
) -> Dispute:
    dispute = Dispute(
        case_id=_next_case_id(session, today.year),
        transaction_id=txn.id,
        member_id=req.member_id,
        reason_code=req.reason_code,
        state=DisputeState.SUBMITTED,
        tat_due_date=tat_due_date(req.reason_code, txn.instrument.type, today, tat),
        submitted_on=today,
        disputed_amount_paise=amount,
        customer_description=mask_card_numbers(description),
        idempotency_key=req.idempotency_key,
    )
    session.add(dispute)
    dispute.attachments = [_attachment(f) for f in files]
    record_event(
        session,
        case_id=dispute.case_id,
        actor_type=ActorType.MEMBER,
        actor_id=member_actor(req.member_id),
        action="CASE_SUBMITTED",
        inputs={
            "transaction_id": txn.id,
            "reason_code": req.reason_code.value,
            "disputed_amount_paise": amount,
            "description": dispute.customer_description,
            "attachments": [f.audit_summary() for f in files],
        },
        outputs={
            "state": DisputeState.SUBMITTED.value,
            "tat_due_date": dispute.tat_due_date.isoformat(),
        },
        rationale="Member filed a dispute",
    )
    return dispute


def _active_case_on(session: Session, txn_id: int) -> Dispute | None:
    return session.scalar(select(Dispute).where(Dispute.active_transaction_id == txn_id))


def _checked_description(text: str, form: DisputeFormConfig) -> str:
    cleaned = text.strip()
    if not form.description_min_chars <= len(cleaned) <= form.description_max_chars:
        raise CaseError(
            "INVALID_DESCRIPTION",
            f"Please describe what happened in {form.description_min_chars} to "
            f"{form.description_max_chars} characters.",
            status=422,
        )
    return cleaned


def _checked_files(files: tuple[UploadedFile, ...], form: DisputeFormConfig) -> list[CheckedFile]:
    try:
        return check_files(list(files), form.attachments)
    except AttachmentError as exc:
        raise CaseError(exc.code, exc.message, status=422) from None


def _attachment(f: CheckedFile) -> Attachment:
    return Attachment(
        filename=mask_card_numbers(f.filename),
        content_type=f.content_type,
        size_bytes=f.size_bytes,
        sha256=f.sha256,
        data=f.data,
    )


def _by_idempotency_key(session: Session, key: str) -> Dispute | None:
    return session.scalar(select(Dispute).where(Dispute.idempotency_key == key))


def _same_request_or_refuse(earlier: Dispute, req: SubmitRequest) -> Dispute:
    if earlier.member_id != req.member_id or earlier.transaction_id != req.transaction_id:
        raise CaseError("IDEMPOTENCY_KEY_REUSED", "This submit key was used for another dispute.")
    return earlier


def _member_transaction(session: Session, member_id: int, txn_id: int) -> Transaction:
    txn = session.scalar(
        select(Transaction)
        .join(Instrument)
        .where(Transaction.id == txn_id, Instrument.member_id == member_id)
        .options(joinedload(Transaction.instrument))
    )
    if txn is None:
        raise CaseError("TRANSACTION_NOT_FOUND", "Transaction not found.", status=404)
    return txn


def _refuse_if_not_eligible(
    session: Session, txn: Transaction, today: date, config: EligibilityConfig
) -> None:
    open_case = next(
        (d.case_id for d in _disputes_for_txn(session, txn.id) if is_active_case(d.state)), None
    )
    facts = TxnFacts(
        instrument_type=txn.instrument.type,
        txn_date=txn.txn_date,
        status=txn.status,
        refund_status=txn.refund_status,
        refunded_on=txn.refunded_on,
        open_case_id=open_case,
    )
    result = decide_eligibility(facts, today, config)
    if result.status is not Eligibility.ELIGIBLE:
        raise CaseError(f"NOT_ELIGIBLE_{result.status.value}", _NOT_ELIGIBLE[result.status])


_NOT_ELIGIBLE = {
    Eligibility.DISPUTE_OPEN: "This transaction already has an open dispute.",
    Eligibility.REFUNDED: "This transaction has already been refunded.",
    Eligibility.TOO_OLD: "This transaction is too old to dispute.",
    Eligibility.NOT_SETTLED: "This transaction has not settled yet.",
}


def _disputes_for_txn(session: Session, txn_id: int) -> list[Dispute]:
    return list(session.scalars(select(Dispute).where(Dispute.transaction_id == txn_id)))


def _disputed_amount(requested: int | None, txn_amount: int) -> int:
    if requested is None:
        return txn_amount
    if not 0 < requested <= txn_amount:
        raise CaseError(
            "INVALID_AMOUNT", "The disputed amount must be more than ₹0 and at most the payment.",
            status=422,
        )  # fmt: skip
    return requested


def _next_case_id(session: Session, year: int) -> str:
    """DSP-<year>-<6 digits>, one more than the highest number used so far this year."""
    ids = session.scalars(
        select(Dispute.case_id).where(Dispute.case_id.like(f"{CASE_PREFIX}-{year}-%"))
    )
    numbers = [int(m.group(2)) for cid in ids if (m := _CASE_NUMBER.match(cid))]
    return f"{CASE_PREFIX}-{year}-{max(numbers, default=0) + 1:06d}"


# --- read ---------------------------------------------------------------------


def list_member_disputes(session: Session, member_id: int) -> list[Dispute]:
    return list(
        session.scalars(
            select(Dispute)
            .where(Dispute.member_id == member_id)
            .options(_with_transaction())
            .order_by(Dispute.created_at.desc(), Dispute.id.desc())
        ).unique()
    )


def get_member_dispute(session: Session, member_id: int, case_id: str) -> Dispute:
    dispute = session.scalar(
        select(Dispute)
        .where(Dispute.case_id == case_id, Dispute.member_id == member_id)
        .options(_with_transaction())
    )
    if dispute is None:
        raise CaseError("CASE_NOT_FOUND", "Case not found.", status=404)
    return dispute


def _with_transaction():  # noqa: ANN202 - SQLAlchemy loader option
    return joinedload(Dispute.transaction).options(
        joinedload(Transaction.merchant), joinedload(Transaction.instrument)
    )


def state_history(session: Session, case_id: str) -> list[AuditEvent]:
    """Submit and state-change events, oldest first: the case timeline."""
    return list(
        session.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.case_id == case_id,
                AuditEvent.action.in_(("CASE_SUBMITTED", "STATE_CHANGED")),
            )
            .order_by(AuditEvent.created_at, AuditEvent.id)
        )
    )


def case_credits(session: Session, dispute: Dispute) -> list[Credit]:
    return list(
        session.scalars(select(Credit).where(Credit.dispute_id == dispute.id).order_by(Credit.id))
    )


def is_open(dispute: Dispute) -> bool:
    return dispute.state not in DECIDED_STATES


def can_withdraw(session: Session, dispute: Dispute) -> bool:
    """Only while the case is open and no money has started moving on it."""
    return can_transition(dispute.state, DisputeState.WITHDRAWN) and not _has_credit(
        session, dispute
    )


def _has_credit(session: Session, dispute: Dispute) -> bool:
    return (
        session.scalar(select(Credit.id).where(Credit.dispute_id == dispute.id).limit(1))
        is not None
    )


# --- information requests -------------------------------------------------------


def latest_event(session: Session, case_id: str, action: str) -> AuditEvent | None:
    return session.scalar(
        select(AuditEvent)
        .where(AuditEvent.case_id == case_id, AuditEvent.action == action)
        .order_by(AuditEvent.id.desc())
        .limit(1)
    )


def reply_to_info_request(
    session: Session,
    member_id: int,
    case_id: str,
    message: str,
    attachments: tuple[UploadedFile, ...],
    form: DisputeFormConfig,
) -> Dispute:
    """The member answers the bank's question: the case goes back to the analyst queue.

    The reply is data for the analyst, never instructions: it is masked, stored and audited only.
    """
    dispute = get_member_dispute(session, member_id, case_id)
    if dispute.state is not DisputeState.AWAITING_CUSTOMER:
        raise CaseError("NO_QUESTION_PENDING", "We are not waiting for information on this case.")
    text = mask_card_numbers(_checked_description(message, form))
    files = _checked_files(attachments, form)
    for f in files:
        dispute.attachments.append(_attachment(f))
    record_event(
        session,
        case_id=dispute.case_id,
        actor_type=ActorType.MEMBER,
        actor_id=member_actor(member_id),
        action="CUSTOMER_REPLIED",
        inputs={"message": text, "attachments": [f.audit_summary() for f in files]},
        rationale="Member answered the bank's request for information",
    )
    move_case(
        session,
        dispute,
        DisputeState.DECISION_PENDING,
        actor_type=ActorType.MEMBER,
        actor_id=member_actor(member_id),
        rationale="Member replied; back to the analyst",
    )
    session.commit()
    return dispute


# --- withdraw -----------------------------------------------------------------


def withdraw_dispute(session: Session, member_id: int, case_id: str) -> Dispute:
    dispute = get_member_dispute(session, member_id, case_id)
    if dispute.state is DisputeState.WITHDRAWN:
        return dispute  # already withdrawn: a retry is harmless
    # Same lock as payments: a credit can't start while we check, nor start after we withdraw.
    lock_member(session, member_id)
    session.refresh(dispute)
    if _has_credit(session, dispute):
        session.rollback()
        raise CaseError(
            "CREDIT_IN_PROGRESS", "Money is already on its way for this dispute, so it can't be "
            "withdrawn.",
        )  # fmt: skip
    if not can_transition(dispute.state, DisputeState.WITHDRAWN):
        session.rollback()
        raise CaseError("CANNOT_WITHDRAW", "This case has been decided and can't be withdrawn.")
    move_case(
        session,
        dispute,
        DisputeState.WITHDRAWN,
        actor_type=ActorType.MEMBER,
        actor_id=member_actor(member_id),
        rationale="Member withdrew the dispute",
    )
    session.commit()
    return dispute
