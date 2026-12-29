"""Bank workbench endpoints: staff list, case queue, analyst case view and decisions, ops summary.

Every endpoint except GET /staff needs a demo staff member in the X-Demo-Staff header.
"""

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from services.api.cases.compensation import CompensationStatus, compensation_view
from services.api.cases.facts import auto_credit_used_on
from services.api.cases.service import CaseError, case_credits
from services.api.db import get_session
from services.api.enums import (
    ActorType,
    CreditStatus,
    CreditType,
    DisputeState,
    InstrumentType,
    ReasonCode,
    RefundStatus,
    TxnStatus,
)
from services.api.models import (
    Attachment,
    AuditEvent,
    AutoCreditBudgetDay,
    Credit,
    DecisionProposal,
    Dispute,
    Member,
    Merchant,
    Transaction,
)
from services.api.review import service
from services.api.review.service import QueueFilter
from services.api.staff import current_analyst, current_staff, get_review_config
from services.api.transactions import get_today
from services.http import service_client
from services.payments.client import HttpPaymentsClient, PaymentsClient
from services.rules.config_loader import (
    AutomationConfig,
    CompensationConfig,
    ReviewConfig,
    StaffMember,
    StaffRole,
    TierConfig,
    automation_config,
    compensation_config,
    tier_config,
)
from services.rules.tiering import merchant_paused
from services.settings import get_settings

router = APIRouter(tags=["workbench"])

ACCOUNT_HISTORY_DAYS = 90


def get_tier_config() -> TierConfig:
    return tier_config()


def get_automation_config() -> AutomationConfig:
    return automation_config()


def get_compensation_config() -> CompensationConfig:
    return compensation_config()


def get_payments() -> Iterator[PaymentsClient]:
    with service_client(get_settings().payments_url, 15.0) as http:
        yield HttpPaymentsClient(http)


Db = Annotated[Session, Depends(get_session)]
Today = Annotated[date, Depends(get_today)]
Staff = Annotated[StaffMember, Depends(current_staff)]
Analyst = Annotated[StaffMember, Depends(current_analyst)]
Tiers = Annotated[TierConfig, Depends(get_tier_config)]
Review = Annotated[ReviewConfig, Depends(get_review_config)]
Automation = Annotated[AutomationConfig, Depends(get_automation_config)]
Compensation = Annotated[CompensationConfig, Depends(get_compensation_config)]
Payments = Annotated[PaymentsClient, Depends(get_payments)]


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None or dt.tzinfo is not None:
        return dt
    return dt.replace(tzinfo=UTC)


# --- staff and form options -----------------------------------------------------


class StaffOut(BaseModel):
    id: str
    name: str
    role: str


class LabelOut(BaseModel):
    id: str
    label: str


class TemplateOut(BaseModel):
    id: str
    title: str
    message: str


class WorkbenchOptionsOut(BaseModel):
    staff: list[StaffOut]
    decline_reasons: list[LabelOut]
    info_request_templates: list[TemplateOut]
    max_info_requests_per_case: int


@router.get("/staff", response_model=WorkbenchOptionsOut)
def staff_and_options(review: Review) -> WorkbenchOptionsOut:
    """Demo staff to sign in as, plus the decline reasons and message templates (from config)."""
    return WorkbenchOptionsOut(
        staff=[StaffOut(id=s.id, name=s.name, role=s.role.value) for s in review.staff],
        decline_reasons=[
            LabelOut(id=k, label=v.analyst) for k, v in review.decline_reasons.items()
        ],
        info_request_templates=[
            TemplateOut(id=k, title=v.title, message=v.message)
            for k, v in review.info_request_templates.items()
        ],
        max_info_requests_per_case=review.max_info_requests_per_case,
    )


# --- queue ----------------------------------------------------------------------


class QueueItemOut(BaseModel):
    case_id: str
    state: DisputeState
    tier: int | None
    reason_code: ReasonCode
    instrument_type: InstrumentType
    merchant_name: str
    member_name: str
    disputed_amount_paise: int
    tat_due_date: date
    overdue: bool
    created_at: datetime
    awaiting_second_analyst: bool
    proposed_by: str | None


class QueueOut(BaseModel):
    today: date
    items: list[QueueItemOut]


@router.get("/review/cases", response_model=QueueOut)
def case_queue(
    session: Db,
    today: Today,
    _staff: Staff,
    automation: Automation,
    compensation: Compensation,
    state: Annotated[DisputeState | None, Query()] = None,
    open_only: Annotated[bool, Query()] = False,
    tier: Annotated[int | None, Query(ge=0, le=3)] = None,
    reason_code: Annotated[ReasonCode | None, Query()] = None,
    instrument: Annotated[InstrumentType | None, Query()] = None,
    due: Annotated[Literal["overdue", "soon"] | None, Query()] = None,
    compensation_waiting: Annotated[bool, Query()] = False,
) -> QueueOut:
    f = QueueFilter(state, open_only, tier, reason_code, instrument, due)
    disputes = service.queue(session, f, today)
    if compensation_waiting:
        waiting = service.compensation_to_approve(
            session, today, compensation, automatic=automation.auto_resolution
        )
        disputes = [d for d in disputes if d.id in waiting]
    proposals = service.proposals_for(session, [d.id for d in disputes])
    names = service.member_names(session, {d.member_id for d in disputes})
    items = [
        QueueItemOut(
            case_id=d.case_id,
            state=d.state,
            tier=d.tier,
            reason_code=d.reason_code,
            instrument_type=d.transaction.instrument.type,
            merchant_name=d.transaction.merchant.name,
            member_name=names.get(d.member_id, "Unknown"),
            disputed_amount_paise=d.disputed_amount_paise,
            tat_due_date=d.tat_due_date,
            overdue=service.is_overdue(d, today),
            created_at=_utc(d.created_at),
            awaiting_second_analyst=d.id in proposals,
            proposed_by=proposals[d.id].proposed_by if d.id in proposals else None,
        )
        for d in disputes
    ]
    return QueueOut(today=today, items=items)


# --- one case -------------------------------------------------------------------


class ReviewTxnOut(BaseModel):
    id: int
    txn_date: date
    amount_paise: int
    merchant_name: str
    instrument_type: InstrumentType
    instrument_label: str
    instrument_masked_id: str
    rrn_or_utr: str
    status: TxnStatus
    refund_status: RefundStatus
    refunded_on: date | None


class ReviewMemberOut(BaseModel):
    id: int
    name: str
    account_opened_on: date
    account_age_days: int
    fraud_flag: bool
    disputes_last_90_days: int


class AuditEventOut(BaseModel):
    id: int
    at: datetime
    actor_type: ActorType
    actor_id: str
    action: str
    rationale: str | None
    inputs: dict[str, Any]
    outputs: dict[str, Any]


class ReviewCreditOut(BaseModel):
    credit_type: CreditType
    amount_paise: int
    status: CreditStatus
    requested_by: str
    posted_at: datetime | None


class ReviewAttachmentOut(BaseModel):
    id: int
    filename: str
    content_type: str
    size_bytes: int


class ProposalOut(BaseModel):
    decision: str
    decline_reason: str | None
    note: str | None
    proposed_by: str
    proposed_at: datetime


class ActionsOut(BaseModel):
    can_decide: bool
    needs_two_analysts: bool
    can_confirm: bool
    can_send_back: bool
    can_request_info: bool
    info_requests_left: int
    blocked_reason: str | None


class CompensationOut(BaseModel):
    status: CompensationStatus
    late_days: int
    amount_paise: int
    can_approve: bool  # this staff member, now


class ReviewCaseOut(BaseModel):
    case_id: str
    state: DisputeState
    tier: int | None
    reason_code: ReasonCode
    disputed_amount_paise: int
    credited_amount_paise: int
    tat_due_date: date
    overdue: bool
    created_at: datetime
    description: str | None
    transaction: ReviewTxnOut
    member: ReviewMemberOut
    attachments: list[ReviewAttachmentOut]
    credits: list[ReviewCreditOut]
    classification: dict[str, Any] | None  # latest CASE_CLASSIFIED / CLASSIFICATION_FAILED
    evidence: dict[str, Any] | None  # latest EVIDENCE_CHECKED
    rule_decisions: list[AuditEventOut]  # tier decisions, routing and payments refusals
    audit: list[AuditEventOut]  # everything, oldest first
    proposal: ProposalOut | None
    actions: ActionsOut
    compensation: CompensationOut | None


_RULE_ACTIONS = ("TIER_DECIDED", "ROUTED_TO_HUMAN", "CREDIT_REFUSED")


def _event_out(e: AuditEvent) -> AuditEventOut:
    return AuditEventOut(
        id=e.id,
        at=_utc(e.created_at),
        actor_type=e.actor_type,
        actor_id=e.actor_id,
        action=e.action,
        rationale=e.rationale,
        inputs=e.inputs or {},
        outputs=e.outputs or {},
    )


def _latest(events: list[AuditEvent], *actions: str) -> AuditEvent | None:
    return next((e for e in reversed(events) if e.action in actions), None)


def _classification(events: list[AuditEvent]) -> dict[str, Any] | None:
    e = _latest(events, "CASE_CLASSIFIED", "CLASSIFICATION_FAILED")
    if e is None:
        return None
    if e.action == "CLASSIFICATION_FAILED":
        return {"failed": True, "error": e.outputs.get("error")}
    return {**e.outputs, "prompt_version": e.inputs.get("prompt_version"), "failed": False}


def _case_out(
    session: Session,
    d: Dispute,
    staff: StaffMember,
    today: date,
    tiers: TierConfig,
    review: ReviewConfig,
) -> ReviewCaseOut:
    events = service.audit_trail(session, d.case_id)
    member = session.get(Member, d.member_id)
    t = d.transaction
    proposal = service.proposal_for(session, d)
    actions = service.actions_for(session, d, staff, tiers, review, events)
    evidence = _latest(events, "EVIDENCE_CHECKED")
    return ReviewCaseOut(
        case_id=d.case_id,
        state=d.state,
        tier=d.tier,
        reason_code=d.reason_code,
        disputed_amount_paise=d.disputed_amount_paise,
        credited_amount_paise=d.credited_amount_paise,
        tat_due_date=d.tat_due_date,
        overdue=service.is_overdue(d, today),
        created_at=_utc(d.created_at),
        description=d.customer_description,
        transaction=ReviewTxnOut(
            id=t.id,
            txn_date=t.txn_date,
            amount_paise=t.amount_paise,
            merchant_name=t.merchant.name,
            instrument_type=t.instrument.type,
            instrument_label=t.instrument.label,
            instrument_masked_id=t.instrument.masked_id,
            rrn_or_utr=t.rrn_or_utr,
            status=t.status,
            refund_status=t.refund_status,
            refunded_on=t.refunded_on,
        ),
        member=ReviewMemberOut(
            id=member.id,
            name=member.display_name,
            account_opened_on=member.account_opened_on,
            account_age_days=(today - member.account_opened_on).days,
            fraud_flag=member.fraud_flag,
            disputes_last_90_days=service.member_dispute_count(
                session, member.id, today - timedelta(days=ACCOUNT_HISTORY_DAYS - 1)
            ),
        ),
        attachments=[
            ReviewAttachmentOut(
                id=a.id, filename=a.filename, content_type=a.content_type, size_bytes=a.size_bytes
            )
            for a in d.attachments
        ],
        credits=[
            ReviewCreditOut(
                credit_type=c.credit_type,
                amount_paise=c.amount_paise,
                status=c.status,
                requested_by=c.requested_by,
                posted_at=_utc(c.posted_at),
            )
            for c in case_credits(session, d)
        ],
        classification=_classification(events),
        evidence=evidence.outputs if evidence else None,
        rule_decisions=[_event_out(e) for e in events if e.action in _RULE_ACTIONS],
        audit=[_event_out(e) for e in events],
        proposal=(
            ProposalOut(
                decision=proposal.decision,
                decline_reason=proposal.decline_reason,
                note=proposal.note,
                proposed_by=proposal.proposed_by,
                proposed_at=_utc(proposal.created_at),
            )
            if proposal
            else None
        ),
        actions=ActionsOut(**actions.__dict__),
        compensation=_compensation_out(session, d, staff, today),
    )


def _compensation_out(
    session: Session, d: Dispute, staff: StaffMember, today: date
) -> CompensationOut | None:
    view = compensation_view(
        session,
        d,
        today,
        get_compensation_config(),
        automatic=get_automation_config().auto_resolution,
    )
    if view is None:
        return None
    return CompensationOut(
        status=view.status,
        late_days=view.late_days,
        amount_paise=view.amount_paise,
        can_approve=staff.role is StaffRole.ANALYST
        and view.status is CompensationStatus.NEEDS_ANALYST,
    )


@router.get("/review/cases/{case_id}", response_model=ReviewCaseOut)
def review_case(
    case_id: str, session: Db, today: Today, staff: Staff, tiers: Tiers, review: Review
) -> ReviewCaseOut:
    return _case_out(session, service.get_case(session, case_id), staff, today, tiers, review)


@router.get("/review/cases/{case_id}/attachments/{attachment_id}")
def download_attachment(case_id: str, attachment_id: int, session: Db, staff: Staff) -> Response:
    """The file as uploaded, always as a download (never shown inline), and the view is audited."""
    dispute = service.get_case(session, case_id)
    att = session.get(Attachment, attachment_id)
    if att is None or att.dispute_id != dispute.id:
        raise CaseError("ATTACHMENT_NOT_FOUND", "File not found.", status=404)
    data, name, kind = att.data, att.filename, att.content_type
    service.record_attachment_viewed(session, dispute, staff, attachment_id, name)
    return Response(
        content=data,
        media_type=kind,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


# --- decisions ------------------------------------------------------------------


class DecideIn(BaseModel):
    decision: Literal["APPROVE", "DECLINE"]
    decline_reason: str | None = Field(default=None, max_length=40)
    note: str | None = Field(default=None, max_length=service.NOTE_MAX + 100)


class NoteIn(BaseModel):
    note: str | None = Field(default=None, max_length=service.NOTE_MAX + 100)


class InfoRequestIn(BaseModel):
    template_id: str = Field(min_length=1, max_length=60)


class DecisionOut(BaseModel):
    outcome: str
    message: str
    case: ReviewCaseOut


def _after(
    session: Session,
    case_id: str,
    staff: StaffMember,
    today: date,
    tiers: TierConfig,
    review: ReviewConfig,
    outcome: str,
    message: str,
) -> DecisionOut:
    session.expire_all()
    case = _case_out(session, service.get_case(session, case_id), staff, today, tiers, review)
    return DecisionOut(outcome=outcome, message=message, case=case)


@router.post("/review/cases/{case_id}/decide", response_model=DecisionOut)
def decide(
    case_id: str,
    body: DecideIn,
    session: Db,
    today: Today,
    staff: Analyst,
    tiers: Tiers,
    review: Review,
    payments: Payments,
) -> DecisionOut:
    """Approve (credit through payments) or decline. Maker-checker cases become a proposal."""
    result = service.decide(
        session,
        case_id,
        staff,
        decision=body.decision,
        decline_reason=body.decline_reason,
        note=body.note,
        tiers=tiers,
        review=review,
        payments=payments,
    )
    return _after(session, case_id, staff, today, tiers, review, result.outcome, result.message)


@router.post("/review/cases/{case_id}/confirm", response_model=DecisionOut)
def confirm(
    case_id: str,
    body: NoteIn,
    session: Db,
    today: Today,
    staff: Analyst,
    tiers: Tiers,
    review: Review,
    payments: Payments,
) -> DecisionOut:
    """Second analyst confirms the proposed decision (maker-checker)."""
    result = service.confirm(
        session, case_id, staff, note=body.note, review=review, payments=payments
    )
    return _after(session, case_id, staff, today, tiers, review, result.outcome, result.message)


@router.post("/review/cases/{case_id}/send-back", response_model=DecisionOut)
def send_back(
    case_id: str,
    body: NoteIn,
    session: Db,
    today: Today,
    staff: Analyst,
    tiers: Tiers,
    review: Review,
) -> DecisionOut:
    """A second analyst does not confirm (or the proposer withdraws): decide again."""
    service.send_back(session, case_id, staff, note=body.note)
    return _after(
        session,
        case_id,
        staff,
        today,
        tiers,
        review,
        "SENT_BACK",
        "Sent back: the case needs a new decision.",
    )


@router.post("/review/cases/{case_id}/request-info", response_model=DecisionOut)
def request_info(
    case_id: str,
    body: InfoRequestIn,
    session: Db,
    today: Today,
    staff: Analyst,
    tiers: Tiers,
    review: Review,
) -> DecisionOut:
    """Ask the customer for more information, with a template message only."""
    service.request_info(session, case_id, staff, template_id=body.template_id, review=review)
    return _after(
        session,
        case_id,
        staff,
        today,
        tiers,
        review,
        "INFO_REQUESTED",
        "Message sent. The case returns to the queue when the customer replies.",
    )


@router.post("/review/cases/{case_id}/approve-compensation", response_model=DecisionOut)
def approve_compensation(
    case_id: str,
    session: Db,
    today: Today,
    staff: Analyst,
    tiers: Tiers,
    review: Review,
    automation: Automation,
    compensation: Compensation,
    payments: Payments,
) -> DecisionOut:
    """Approve late-case compensation that is above the automatic limit."""
    result = service.approve_compensation(
        session,
        case_id,
        staff,
        today=today,
        config=compensation,
        automatic=automation.auto_resolution,
        payments=payments,
    )
    return _after(session, case_id, staff, today, tiers, review, result.outcome, result.message)


# --- ops dashboard --------------------------------------------------------------


class PausedMerchantOut(BaseModel):
    merchant_name: str
    disputes_today: int


class OpsSummaryOut(BaseModel):
    today: date
    by_state: dict[str, int]
    open_by_tier: dict[str, int]  # "0".."3" and "untiered"
    open_cases: int
    past_due: int
    due_soon: int
    awaiting_decision: int
    awaiting_second_analyst: int
    awaiting_customer: int
    auto_credit_used_today_paise: int
    auto_credit_daily_budget_paise: int
    instant_credits_today: int
    credited_today_paise: int
    paused_merchants: list[PausedMerchantOut]
    merchant_guard_limit: int
    auto_resolution_on: bool
    compensation_auto_used_today_paise: int
    compensation_daily_budget_paise: int
    compensation_paid_today_paise: int  # automatic and analyst-approved
    compensation_to_approve: int


@router.get("/ops/summary", response_model=OpsSummaryOut)
def ops_summary(
    session: Db,
    today: Today,
    _staff: Staff,
    tiers: Tiers,
    automation: Automation,
    compensation: Compensation,
) -> OpsSummaryOut:
    by_state = {s.value: 0 for s in DisputeState}
    for state, n in session.execute(
        select(Dispute.state, func.count(Dispute.id)).group_by(Dispute.state)
    ):
        by_state[DisputeState(state).value] = n
    open_states = [s for s in DisputeState if s not in service.CLOSED_STATES]
    open_by_tier = {"0": 0, "1": 0, "2": 0, "3": 0, "untiered": 0}
    for tier, n in session.execute(
        select(Dispute.tier, func.count(Dispute.id))
        .where(Dispute.state.in_(open_states))
        .group_by(Dispute.tier)
    ):
        open_by_tier["untiered" if tier is None else str(tier)] = n
    open_q = select(func.count(Dispute.id)).where(Dispute.state.in_(open_states))
    soon = today + timedelta(days=service.SOON_DAYS)
    return OpsSummaryOut(
        today=today,
        by_state=by_state,
        open_by_tier=open_by_tier,
        open_cases=session.scalar(open_q) or 0,
        past_due=session.scalar(open_q.where(Dispute.tat_due_date < today)) or 0,
        due_soon=session.scalar(
            open_q.where(Dispute.tat_due_date >= today, Dispute.tat_due_date <= soon)
        )
        or 0,
        awaiting_decision=by_state[DisputeState.DECISION_PENDING.value],
        awaiting_second_analyst=session.scalar(select(func.count(DecisionProposal.id))) or 0,
        awaiting_customer=by_state[DisputeState.AWAITING_CUSTOMER.value],
        auto_credit_used_today_paise=auto_credit_used_on(session, today),
        auto_credit_daily_budget_paise=tiers.tier0.daily_budget_paise,
        instant_credits_today=session.scalar(
            select(func.count(Credit.id)).where(
                Credit.business_date == today, Credit.credit_type == CreditType.INSTANT
            )
        )
        or 0,
        credited_today_paise=session.scalar(
            select(func.sum(Credit.amount_paise)).where(
                Credit.business_date == today, Credit.status == CreditStatus.POSTED
            )
        )
        or 0,
        paused_merchants=_paused_merchants(session, today, tiers),
        merchant_guard_limit=tiers.merchant_guard.max_disputes_per_day,
        auto_resolution_on=automation.auto_resolution,
        compensation_auto_used_today_paise=session.scalar(
            select(AutoCreditBudgetDay.compensation_used_paise).where(
                AutoCreditBudgetDay.day == today
            )
        )
        or 0,
        compensation_daily_budget_paise=compensation.daily_budget_paise,
        compensation_paid_today_paise=session.scalar(
            select(func.sum(Credit.amount_paise)).where(
                Credit.posted_on == today,
                Credit.credit_type == CreditType.TAT_COMPENSATION,
                Credit.status == CreditStatus.POSTED,
            )
        )
        or 0,
        compensation_to_approve=len(
            service.compensation_to_approve(
                session, today, compensation, automatic=automation.auto_resolution
            )
        ),
    )


def _paused_merchants(session: Session, today: date, tiers: TierConfig) -> list[PausedMerchantOut]:
    rows = session.execute(
        select(Merchant.name, func.count(Dispute.id))
        .join(Transaction, Transaction.merchant_id == Merchant.id)
        .join(Dispute, Dispute.transaction_id == Transaction.id)
        .where(Dispute.submitted_on == today)
        .group_by(Merchant.id, Merchant.name)
    )
    return sorted(
        (
            PausedMerchantOut(merchant_name=name, disputes_today=n)
            for name, n in rows
            if merchant_paused(n, tiers)
        ),
        key=lambda m: -m.disputes_today,
    )
