"""Bank workbench logic: the case queue, the analyst's view of a case, and human decisions.

Hard limits (CLAUDE.md):
- Humans decide only cases waiting for a decision (DECISION_PENDING), never one an automatic credit
  is still finishing.
- Money moves only through services/payments, which re-checks the rules (including maker-checker)
  and may refuse. Approval is recorded only after payments confirms the credit.
- Maker-checker: a Tier 3 case, or an amount above the Tier 2 limit, needs two different analysts.
  The first one proposes; the second confirms or sends it back. The proposer can't confirm.
- Messages to customers are templates only. Every action writes audit events.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from services.api.audit import record_event
from services.api.cases.compensation import (
    CompensationStatus,
    compensation_view,
    unpaid_cases,
)
from services.api.cases.service import CaseError
from services.api.cases.state_machine import move_case
from services.api.enums import (
    ActorType,
    CreditStatus,
    CreditType,
    DisputeState,
    InstrumentType,
    ReasonCode,
)
from services.api.locks import lock_member
from services.api.models import (
    AuditEvent,
    Credit,
    DecisionProposal,
    Dispute,
    Instrument,
    Member,
    Transaction,
)
from services.masking import mask_card_numbers
from services.payments.client import PaymentsClient
from services.rules.config_loader import (
    CompensationConfig,
    ReviewConfig,
    StaffMember,
    TierConfig,
)
from services.rules.credits import approvals_needed

S = DisputeState
APPROVE, DECLINE = "APPROVE", "DECLINE"
NOTE_MAX = 1000
_AUTOMATIC = (ActorType.RULES, ActorType.AGENT)


# --- queue ----------------------------------------------------------------------


@dataclass(frozen=True)
class QueueFilter:
    state: DisputeState | None = None
    open_only: bool = False
    tier: int | None = None
    reason_code: ReasonCode | None = None
    instrument: InstrumentType | None = None
    due: str | None = None  # "overdue" | "soon" (due within 2 days, not overdue)


SOON_DAYS = 2


def queue(session: Session, f: QueueFilter, today: date) -> list[Dispute]:
    """Matching cases, earliest due date first (so overdue cases come first)."""
    stmt = (
        select(Dispute)
        .join(Transaction, Dispute.transaction_id == Transaction.id)
        .join(Instrument, Transaction.instrument_id == Instrument.id)
        .options(_with_details())
        .order_by(Dispute.tat_due_date, Dispute.created_at, Dispute.id)
    )
    if f.state is not None:
        stmt = stmt.where(Dispute.state == f.state)
    if f.open_only:
        stmt = stmt.where(Dispute.state.not_in(CLOSED_STATES))
    if f.tier is not None:
        stmt = stmt.where(Dispute.tier == f.tier)
    if f.reason_code is not None:
        stmt = stmt.where(Dispute.reason_code == f.reason_code)
    if f.instrument is not None:
        stmt = stmt.where(Instrument.type == f.instrument)
    if f.due == "overdue":
        stmt = stmt.where(Dispute.tat_due_date < today, Dispute.state.not_in(CLOSED_STATES))
    elif f.due == "soon":
        stmt = stmt.where(
            Dispute.tat_due_date >= today,
            Dispute.tat_due_date <= today + timedelta(days=SOON_DAYS),
            Dispute.state.not_in(CLOSED_STATES),
        )
    return list(session.scalars(stmt).unique())


CLOSED_STATES = (S.APPROVED, S.DECLINED, S.CLOSED, S.WITHDRAWN)


def _with_details():  # noqa: ANN202 - SQLAlchemy loader option
    return joinedload(Dispute.transaction).options(
        joinedload(Transaction.merchant), joinedload(Transaction.instrument)
    )


def is_overdue(d: Dispute, today: date) -> bool:
    return d.state not in CLOSED_STATES and d.tat_due_date < today


def proposals_for(session: Session, dispute_ids: list[int]) -> dict[int, DecisionProposal]:
    if not dispute_ids:
        return {}
    rows = session.scalars(
        select(DecisionProposal).where(DecisionProposal.dispute_id.in_(dispute_ids))
    )
    return {p.dispute_id: p for p in rows}


def member_names(session: Session, member_ids: set[int]) -> dict[int, str]:
    if not member_ids:
        return {}
    rows = session.execute(select(Member.id, Member.display_name).where(Member.id.in_(member_ids)))
    return {r.id: r.display_name for r in rows}


# --- one case -------------------------------------------------------------------


def get_case(session: Session, case_id: str) -> Dispute:
    dispute = session.scalar(
        select(Dispute).where(Dispute.case_id == case_id).options(_with_details())
    )
    if dispute is None:
        raise CaseError("CASE_NOT_FOUND", "Case not found.", status=404)
    return dispute


def proposal_for(session: Session, dispute: Dispute) -> DecisionProposal | None:
    return session.scalar(select(DecisionProposal).where(DecisionProposal.dispute_id == dispute.id))


def audit_trail(session: Session, case_id: str) -> list[AuditEvent]:
    return list(
        session.scalars(
            select(AuditEvent)
            .where(AuditEvent.case_id == case_id)
            .order_by(AuditEvent.created_at, AuditEvent.id)
        )
    )


def member_dispute_count(session: Session, member_id: int, since: date) -> int:
    return (
        session.scalar(
            select(func.count(Dispute.id)).where(
                Dispute.member_id == member_id, Dispute.submitted_on >= since
            )
        )
        or 0
    )


def info_requests_made(events: list[AuditEvent]) -> int:
    return sum(1 for e in events if e.action == "INFO_REQUESTED")


def automatic_credit_in_flight(session: Session, dispute: Dispute) -> bool:
    """The automatic process owns this case for now: the rules or the agent have started a credit
    (whatever its status), or the agent has recommended approval and is asking payments (a Tier 1
    case in DECISION_PENDING; a refusal moves it to Tier 2). The worker finishes it either way."""
    if dispute.state is S.DECISION_PENDING and dispute.tier == 1:
        return True
    return (
        session.scalar(
            select(Credit.id).where(
                Credit.dispute_id == dispute.id, Credit.requested_by_type.in_(_AUTOMATIC)
            )
        )
        is not None
    )


def human_credit_pending(session: Session, dispute: Dispute) -> bool:
    """An analyst's approval whose credit the ledger has not confirmed yet."""
    return (
        session.scalar(
            select(Credit.id).where(
                Credit.dispute_id == dispute.id,
                Credit.requested_by_type == ActorType.HUMAN,
                Credit.status == CreditStatus.PENDING,
            )
        )
        is not None
    )


@dataclass(frozen=True)
class Actions:
    """What this analyst may do with this case right now, and why not if nothing."""

    can_decide: bool
    needs_two_analysts: bool
    can_confirm: bool
    can_send_back: bool
    can_request_info: bool
    info_requests_left: int
    blocked_reason: str | None


def actions_for(
    session: Session,
    dispute: Dispute,
    staff: StaffMember,
    tiers: TierConfig,
    review: ReviewConfig,
    events: list[AuditEvent],
) -> Actions:
    proposal = proposal_for(session, dispute)
    needs_two = approvals_needed(dispute.tier, dispute.disputed_amount_paise, tiers) == 2
    left = max(0, review.max_info_requests_per_case - info_requests_made(events))
    blocked = _blocked_reason(session, dispute, staff)
    if blocked:
        return Actions(False, needs_two, False, False, False, left, blocked)
    if proposal is not None:
        mine = proposal.proposed_by == staff.id
        return Actions(
            can_decide=False,
            needs_two_analysts=needs_two,
            can_confirm=not mine,
            can_send_back=True,
            can_request_info=False,
            info_requests_left=left,
            blocked_reason=(
                "You proposed this decision: a second analyst must confirm it." if mine else None
            ),
        )
    return Actions(True, needs_two, False, False, left > 0, left, None)


def _blocked_reason(session: Session, dispute: Dispute, staff: StaffMember) -> str | None:
    if staff.role.value != "ANALYST":
        return "Only analysts can decide cases."
    if dispute.state is S.AWAITING_CUSTOMER:
        return "Waiting for the customer to reply."
    if dispute.state is not S.DECISION_PENDING:
        return "Only cases waiting for a decision can be decided."
    if automatic_credit_in_flight(session, dispute):
        return "The automatic process is crediting this case. It will finish on its own."
    return None


def _refuse_if_credit_pending(session: Session, dispute: Dispute) -> None:
    if human_credit_pending(session, dispute):
        raise CaseError(
            "CREDIT_IN_PROGRESS",
            "An approval for this case is still being credited. Approve again to finish it; it "
            "can't be declined or sent back to the customer now.",
        )


def _lock_and_recheck(session: Session, dispute: Dispute, staff: StaffMember) -> None:
    """Take the member's lock (the same one payments takes) and check again, so a credit can't
    start between our check and our write. Only for changes that make no HTTP call."""
    lock_member(session, dispute.member_id)
    session.refresh(dispute)
    try:
        _check_open_for_decision(session, dispute, staff)
        _refuse_if_credit_pending(session, dispute)
    except CaseError:
        session.rollback()
        raise


# --- decisions ------------------------------------------------------------------


@dataclass(frozen=True)
class DecisionResult:
    outcome: str  # "APPROVED" | "DECLINED" | "PROPOSED" | "CREDIT_PENDING"
    message: str


def decide(
    session: Session,
    case_id: str,
    staff: StaffMember,
    *,
    decision: str,
    decline_reason: str | None,
    note: str | None,
    tiers: TierConfig,
    review: ReviewConfig,
    payments: PaymentsClient,
) -> DecisionResult:
    dispute = get_case(session, case_id)
    _check_open_for_decision(session, dispute, staff)
    if proposal_for(session, dispute) is not None:
        raise CaseError("PROPOSAL_PENDING", "A decision is already waiting for a second analyst.")
    reason = _checked_decline_reason(decision, decline_reason, review)
    clean_note = _clean_note(note)

    if approvals_needed(dispute.tier, dispute.disputed_amount_paise, tiers) == 2:
        if decision == DECLINE:
            _refuse_if_credit_pending(session, dispute)
        session.add(
            DecisionProposal(
                dispute_id=dispute.id,
                decision=decision,
                decline_reason=reason,
                note=clean_note,
                proposed_by=staff.id,
            )
        )
        action = "APPROVAL_PROPOSED" if decision == APPROVE else "DECLINE_PROPOSED"
        _event(session, dispute, staff, action,
               inputs={"decline_reason": reason, "note": clean_note},
               outputs={"waiting_for": "second analyst"},
               rationale="Maker-checker: a second analyst must confirm")  # fmt: skip
        try:
            session.commit()
        except IntegrityError:  # another analyst proposed at the same moment and got there first
            session.rollback()
            raise CaseError(
                "PROPOSAL_PENDING", "A decision is already waiting for a second analyst."
            ) from None
        return DecisionResult("PROPOSED", "Sent to a second analyst to confirm.")
    return _carry_out(session, dispute, staff, decision, reason, clean_note, (), payments, review)


def confirm(
    session: Session,
    case_id: str,
    staff: StaffMember,
    *,
    note: str | None,
    review: ReviewConfig,
    payments: PaymentsClient,
) -> DecisionResult:
    dispute = get_case(session, case_id)
    _check_open_for_decision(session, dispute, staff)
    proposal = proposal_for(session, dispute)
    if proposal is None:
        raise CaseError("NO_PROPOSAL", "There is no decision waiting to be confirmed.")
    if proposal.proposed_by == staff.id:
        raise CaseError(
            "SAME_ANALYST", "You proposed this decision: a different analyst must confirm it.",
            status=403,
        )  # fmt: skip
    note_text = _clean_note(note) or proposal.note
    return _carry_out(
        session, dispute, staff, proposal.decision, proposal.decline_reason, note_text,
        (proposal.proposed_by,), payments, review,
    )  # fmt: skip


def send_back(session: Session, case_id: str, staff: StaffMember, *, note: str | None) -> None:
    dispute = get_case(session, case_id)
    proposal = proposal_for(session, dispute)
    if proposal is None:
        raise CaseError("NO_PROPOSAL", "There is no decision waiting to be confirmed.")
    clean = _clean_note(note)
    _event(session, dispute, staff, "PROPOSAL_SENT_BACK",
           inputs={"proposal": proposal.decision, "proposed_by": proposal.proposed_by,
                   "note": clean},
           rationale="Withdrawn by the proposer" if proposal.proposed_by == staff.id
           else "Second analyst did not confirm")  # fmt: skip
    session.delete(proposal)
    session.commit()


def request_info(
    session: Session, case_id: str, staff: StaffMember, *, template_id: str, review: ReviewConfig
) -> None:
    dispute = get_case(session, case_id)
    _check_open_for_decision(session, dispute, staff)
    if proposal_for(session, dispute) is not None:
        raise CaseError("PROPOSAL_PENDING", "A decision is waiting for a second analyst.")
    template = review.info_request_templates.get(template_id)
    if template is None:
        raise CaseError("UNKNOWN_TEMPLATE", "Choose one of the message templates.", status=422)
    if info_requests_made(audit_trail(session, case_id)) >= review.max_info_requests_per_case:
        raise CaseError(
            "INFO_REQUEST_LIMIT",
            f"This case has already gone back to the customer "
            f"{review.max_info_requests_per_case} times.",
        )
    _lock_and_recheck(session, dispute, staff)
    _event(session, dispute, staff, "INFO_REQUESTED",
           inputs={"template_id": template_id},
           outputs={"title": template.title, "message": template.message},
           rationale="Analyst asked the customer for more information")  # fmt: skip
    move_case(session, dispute, S.AWAITING_CUSTOMER, actor_type=ActorType.HUMAN,
              actor_id=staff.id, rationale=f"Asked the customer: {template.title}")  # fmt: skip
    session.commit()


def _check_open_for_decision(session: Session, dispute: Dispute, staff: StaffMember) -> None:
    blocked = _blocked_reason(session, dispute, staff)
    if blocked:
        raise CaseError("NOT_DECIDABLE", blocked)


def _checked_decline_reason(decision: str, reason: str | None, review: ReviewConfig) -> str | None:
    if decision == APPROVE:
        return None
    if decision != DECLINE:
        raise CaseError("UNKNOWN_DECISION", "Choose approve or decline.", status=422)
    if reason not in review.decline_reasons:
        raise CaseError("DECLINE_REASON_REQUIRED", "Choose a reason for the decline.", status=422)
    return reason


def _clean_note(note: str | None) -> str | None:
    if note is None or not note.strip():
        return None
    text = note.strip()
    if len(text) > NOTE_MAX:
        raise CaseError("NOTE_TOO_LONG", f"Keep the note under {NOTE_MAX} characters.", status=422)
    return mask_card_numbers(text)


def _carry_out(
    session: Session,
    dispute: Dispute,
    staff: StaffMember,
    decision: str,
    decline_reason: str | None,
    note: str | None,
    other_approvers: tuple[str, ...],
    payments: PaymentsClient,
    review: ReviewConfig,
) -> DecisionResult:
    if decision == DECLINE:
        _lock_and_recheck(session, dispute, staff)
        _record_decision(session, dispute, staff, DECLINE, decline_reason, note, other_approvers)
        move_case(session, dispute, S.DECLINED, actor_type=ActorType.HUMAN, actor_id=staff.id,
                  rationale=review.decline_reasons[decline_reason or ""].analyst)  # fmt: skip
        _drop_proposal(session, dispute)
        session.commit()
        return DecisionResult("DECLINED", "Declined. The customer can see the reason.")
    return _approve(session, dispute, staff, note, other_approvers, payments)


def _approve(
    session: Session,
    dispute: Dispute,
    staff: StaffMember,
    note: str | None,
    other_approvers: tuple[str, ...],
    payments: PaymentsClient,
) -> DecisionResult:
    amount = _approval_amount(session, dispute)
    body: dict[str, Any] = {
        "case_id": dispute.case_id,
        "credit_type": CreditType.DISPUTE_APPROVED.value,
        "amount_paise": amount,
        "requested_by_type": ActorType.HUMAN.value,
        "requested_by": staff.id,
        "approvers": list(other_approvers),
        "rationale": note or "Approved by analyst",
    }
    try:
        result = payments.request_credit(body)
    except httpx.HTTPError:
        raise CaseError(
            "PAYMENTS_UNAVAILABLE", "Payments is not reachable. Nothing was credited; try again.",
            status=503,
        ) from None  # fmt: skip
    session.expire_all()  # payments wrote in its own session
    dispute = get_case(session, dispute.case_id)
    if result["outcome"] == "REFUSED":
        reasons = ", ".join(result["reasons"])
        raise CaseError("CREDIT_REFUSED", f"Payments refused the credit ({reasons}).")
    if result["outcome"] == "PENDING":
        return DecisionResult(
            "CREDIT_PENDING",
            "The credit has started but the ledger hasn't confirmed it. Approve again to finish: "
            "it will not be paid twice.",
        )
    _record_decision(session, dispute, staff, APPROVE, None, note, other_approvers)
    move_case(session, dispute, S.APPROVED, actor_type=ActorType.HUMAN, actor_id=staff.id,
              rationale="Approved; credit posted by payments",
              details={"ledger_reference": result["ledger_reference"]})  # fmt: skip
    _drop_proposal(session, dispute)
    session.commit()
    return DecisionResult("APPROVED", "Approved and credited to the customer.")


def compensation_to_approve(
    session: Session, today: date, config: CompensationConfig, *, automatic: bool
) -> set[int]:
    """Ids of approved late cases whose compensation waits for an analyst."""
    return {
        d.id
        for d in unpaid_cases(session, config)
        if (v := compensation_view(session, d, today, config, automatic=automatic))
        and v.status is CompensationStatus.NEEDS_ANALYST
    }


def approve_compensation(
    session: Session,
    case_id: str,
    staff: StaffMember,
    *,
    today: date,
    config: CompensationConfig,
    automatic: bool,
    payments: PaymentsClient,
) -> DecisionResult:
    """An analyst approves late-case compensation the job may not pay by itself. The amount comes
    from the rules, never from the analyst, and payments works it out again."""
    dispute = get_case(session, case_id)
    view = compensation_view(session, dispute, today, config, automatic=automatic)
    waiting = (CompensationStatus.NEEDS_ANALYST, CompensationStatus.POSTING)
    if view is None or view.status not in waiting:
        raise CaseError("NO_COMPENSATION_TO_APPROVE", "No compensation is waiting for approval.")
    body = {
        "case_id": case_id,
        "credit_type": CreditType.TAT_COMPENSATION.value,
        "amount_paise": view.amount_paise,
        "requested_by_type": ActorType.HUMAN.value,
        "requested_by": staff.id,
        "rationale": f"Compensation for {view.late_days} late day(s), approved by analyst",
    }
    session.rollback()  # hold nothing open while payments works
    try:
        result = payments.request_credit(body)
    except httpx.HTTPError:
        raise CaseError(
            "PAYMENTS_UNAVAILABLE", "Payments did not answer. Try again: it is never paid twice.",
            status=503,
        ) from None  # fmt: skip
    if result["outcome"] == "REFUSED":
        reasons = ", ".join(result["reasons"])
        raise CaseError("CREDIT_REFUSED", f"Payments refused the compensation ({reasons}).")
    if result["outcome"] == "PENDING":
        return DecisionResult(
            "CREDIT_PENDING",
            "The compensation has started but the ledger hasn't confirmed it. It will finish by "
            "itself and will not be paid twice.",
        )
    return DecisionResult("COMPENSATED", "Compensation approved and credited to the customer.")


def _approval_amount(session: Session, dispute: Dispute) -> int:
    """The rest of the disputed amount; on a retry, the amount of the credit already started."""
    started = session.scalar(
        select(Credit.amount_paise).where(
            Credit.dispute_id == dispute.id,
            Credit.credit_type == CreditType.DISPUTE_APPROVED,
            Credit.requested_by_type == ActorType.HUMAN,
        )
    )
    if started:
        return int(started)
    credited = session.scalar(
        select(func.sum(Credit.amount_paise)).where(
            Credit.dispute_id == dispute.id,
            Credit.credit_type != CreditType.TAT_COMPENSATION,
        )
    )
    remaining = dispute.disputed_amount_paise - int(credited or 0)
    if remaining <= 0:
        raise CaseError("NOTHING_TO_CREDIT", "The disputed amount has already been credited.")
    return remaining


def _record_decision(
    session: Session,
    dispute: Dispute,
    staff: StaffMember,
    decision: str,
    decline_reason: str | None,
    note: str | None,
    other_approvers: tuple[str, ...],
) -> None:
    default = "Approved by analyst" if decision == APPROVE else "Declined by analyst"
    _event(session, dispute, staff, "CASE_DECIDED",
           inputs={"note": note, "approvers": [*other_approvers, staff.id]},
           outputs={"decision": decision, "decline_reason": decline_reason},
           rationale=note or default)  # fmt: skip


def _drop_proposal(session: Session, dispute: Dispute) -> None:
    proposal = proposal_for(session, dispute)
    if proposal is not None:
        session.delete(proposal)


def _event(
    session: Session,
    dispute: Dispute,
    staff: StaffMember,
    action: str,
    *,
    inputs: dict[str, Any] | None = None,
    outputs: dict[str, Any] | None = None,
    rationale: str | None = None,
) -> None:
    record_event(session, case_id=dispute.case_id, actor_type=ActorType.HUMAN, actor_id=staff.id,
                 action=action, inputs=inputs, outputs=outputs, rationale=rationale)  # fmt: skip


def record_attachment_viewed(session: Session, dispute: Dispute, staff: StaffMember,
                             attachment_id: int, filename: str) -> None:  # fmt: skip
    _event(session, dispute, staff, "ATTACHMENT_VIEWED",
           inputs={"attachment_id": attachment_id, "filename": filename})  # fmt: skip
    session.commit()
