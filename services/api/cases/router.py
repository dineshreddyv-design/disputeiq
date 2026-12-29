"""Customer case endpoints: file, list, view and withdraw a dispute.

The bank-side endpoints (queue, decide) arrive in step 6.
"""

from datetime import UTC, date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from services.api.cases import service
from services.api.cases.attachments import UploadedFile
from services.api.cases.compensation import CompensationStatus, compensation_view
from services.api.cases.service import CaseError, SubmitRequest
from services.api.db import get_session
from services.api.enums import (
    ActorType,
    CreditStatus,
    CreditType,
    DisputeState,
    InstrumentType,
    ReasonCode,
)
from services.api.models import AuditEvent, Credit, Dispute
from services.api.transactions import get_eligibility_config, get_today
from services.rules.config_loader import (
    DisputeFormConfig,
    EligibilityConfig,
    TatConfig,
    automation_config,
    compensation_config,
    dispute_form_config,
    review_config,
    tat_config,
)

router = APIRouter(tags=["disputes"])

# Hard caps on what the API will even read. The real limits come from disputes.yaml.
DESCRIPTION_HARD_MAX = 5000
FILENAME_HARD_MAX = 255


def get_tat_config() -> TatConfig:
    return tat_config()


def get_dispute_form_config() -> DisputeFormConfig:
    return dispute_form_config()


# --- shapes -------------------------------------------------------------------


class AttachmentIn(BaseModel):
    filename: str = Field(min_length=1, max_length=FILENAME_HARD_MAX)
    data_base64: str = Field(min_length=1)


class SubmitIn(BaseModel):
    transaction_id: int
    reason_code: ReasonCode
    description: str = Field(max_length=DESCRIPTION_HARD_MAX)
    # A fresh random id (UUID) per filing, created by the app. A retry reuses it.
    idempotency_key: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    disputed_amount_paise: int | None = Field(default=None, gt=0)
    attachments: list[AttachmentIn] = Field(default_factory=list)


class CaseTransactionOut(BaseModel):
    id: int
    txn_date: date
    amount_paise: int
    merchant_name: str
    instrument_type: InstrumentType
    instrument_label: str
    instrument_masked_id: str


class TimelineEntryOut(BaseModel):
    state: DisputeState
    at: datetime
    actor_type: ActorType


class CreditOut(BaseModel):
    credit_type: CreditType
    amount_paise: int
    status: CreditStatus
    posted_at: datetime | None


class AttachmentOut(BaseModel):
    filename: str
    content_type: str
    size_bytes: int


class InfoRequestOut(BaseModel):
    title: str
    message: str
    requested_at: datetime


class CaseSummaryOut(BaseModel):
    case_id: str
    state: DisputeState
    is_open: bool
    reason_code: ReasonCode
    disputed_amount_paise: int
    credited_amount_paise: int
    tat_due_date: date
    created_at: datetime
    transaction: CaseTransactionOut


class CompensationOut(BaseModel):
    """Late-case compensation as the member sees it: possible, on its way, or paid."""

    status: Literal["ACCRUING", "ON_ITS_WAY", "PAID"]
    late_days: int
    amount_paise: int


class CaseDetailOut(CaseSummaryOut):
    description: str | None
    tier: int | None
    can_withdraw: bool
    timeline: list[TimelineEntryOut]
    credits: list[CreditOut]
    attachments: list[AttachmentOut]
    info_request: InfoRequestOut | None  # the bank's question, while waiting for the member
    decline_reason: str | None  # in the member's words, when declined
    overdue: bool  # still open after the resolve-by date
    compensation: CompensationOut | None


class AttachmentRulesOut(BaseModel):
    max_files: int
    max_bytes_per_file: int
    allowed_types: list[str]


class DisputeFormOut(BaseModel):
    """Limits the "File a dispute" form must respect, from disputes.yaml."""

    reason_codes: list[ReasonCode]
    description_min_chars: int
    description_max_chars: int
    attachments: AttachmentRulesOut


class CaseListOut(BaseModel):
    member_id: int
    items: list[CaseSummaryOut]


class ErrorOut(BaseModel):
    code: str
    message: str


def _utc(dt: datetime | None) -> datetime | None:
    """Times are stored in UTC; SQLite gives them back without the zone, so add it again."""
    if dt is None or dt.tzinfo is not None:
        return dt
    return dt.replace(tzinfo=UTC)


def _summary(d: Dispute) -> dict:
    t = d.transaction
    return {
        "case_id": d.case_id,
        "state": d.state,
        "is_open": service.is_open(d),
        "reason_code": d.reason_code,
        "disputed_amount_paise": d.disputed_amount_paise,
        "credited_amount_paise": d.credited_amount_paise,
        "tat_due_date": d.tat_due_date,
        "created_at": _utc(d.created_at),
        "transaction": CaseTransactionOut(
            id=t.id,
            txn_date=t.txn_date,
            amount_paise=t.amount_paise,
            merchant_name=t.merchant.name,
            instrument_type=t.instrument.type,
            instrument_label=t.instrument.label,
            instrument_masked_id=t.instrument.masked_id,
        ),
    }


def _timeline(events: list[AuditEvent]) -> list[TimelineEntryOut]:
    entries = []
    for ev in events:
        state = ev.outputs.get("to") or ev.outputs.get("state")
        if state:
            entries.append(
                TimelineEntryOut(state=state, at=_utc(ev.created_at), actor_type=ev.actor_type)
            )
    return entries


def _info_request(session: Session, d: Dispute) -> InfoRequestOut | None:
    if d.state is not DisputeState.AWAITING_CUSTOMER:
        return None
    ev = service.latest_event(session, d.case_id, "INFO_REQUESTED")
    if ev is None:
        return None
    return InfoRequestOut(
        title=ev.outputs["title"], message=ev.outputs["message"], requested_at=_utc(ev.created_at)
    )


def _decline_reason(session: Session, d: Dispute) -> str | None:
    if d.state is not DisputeState.DECLINED:
        return None
    ev = service.latest_event(session, d.case_id, "CASE_DECIDED")
    reason = review_config().decline_reasons.get((ev.outputs if ev else {}).get("decline_reason"))
    return reason.customer if reason else None


def _compensation(session: Session, d: Dispute, today: date) -> CompensationOut | None:
    view = compensation_view(
        session,
        d,
        today,
        compensation_config(),
        automatic=automation_config().auto_resolution,
    )
    if view is None:
        return None
    status = view.status.value if view.status in _SHOWN_AS_IS else "ON_ITS_WAY"
    return CompensationOut(status=status, late_days=view.late_days, amount_paise=view.amount_paise)


_SHOWN_AS_IS = (CompensationStatus.ACCRUING, CompensationStatus.PAID)


def _detail(session: Session, d: Dispute, today: date) -> CaseDetailOut:
    return CaseDetailOut(
        **_summary(d),
        description=d.customer_description,
        tier=d.tier,
        can_withdraw=service.can_withdraw(session, d),
        timeline=_timeline(service.state_history(session, d.case_id)),
        credits=[_credit(c) for c in service.case_credits(session, d)],
        attachments=[
            AttachmentOut(filename=a.filename, content_type=a.content_type, size_bytes=a.size_bytes)
            for a in d.attachments
        ],
        info_request=_info_request(session, d),
        decline_reason=_decline_reason(session, d),
        overdue=service.is_open(d) and d.tat_due_date < today,
        compensation=_compensation(session, d, today),
    )


def _credit(c: Credit) -> CreditOut:
    return CreditOut(
        credit_type=c.credit_type, amount_paise=c.amount_paise, status=c.status,
        posted_at=_utc(c.posted_at),
    )  # fmt: skip


def _error(exc: CaseError) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={"code": exc.code, "message": exc.message})


_ERRORS = {404: {"model": ErrorOut}, 409: {"model": ErrorOut}}

# --- endpoints ----------------------------------------------------------------


@router.get("/dispute-form", response_model=DisputeFormOut)
def dispute_form(
    form: Annotated[DisputeFormConfig, Depends(get_dispute_form_config)],
) -> DisputeFormOut:
    return DisputeFormOut(
        reason_codes=list(ReasonCode),
        description_min_chars=form.description_min_chars,
        description_max_chars=form.description_max_chars,
        attachments=AttachmentRulesOut(**form.attachments.model_dump()),
    )


@router.post(
    "/members/{member_id}/disputes",
    response_model=CaseDetailOut,
    status_code=201,
    responses={200: {"model": CaseDetailOut}, **_ERRORS, 422: {"model": ErrorOut}},
)
def submit(
    member_id: int,
    body: SubmitIn,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
    today: Annotated[date, Depends(get_today)],
    eligibility: Annotated[EligibilityConfig, Depends(get_eligibility_config)],
    tat: Annotated[TatConfig, Depends(get_tat_config)],
    form: Annotated[DisputeFormConfig, Depends(get_dispute_form_config)],
) -> CaseDetailOut | JSONResponse:
    """File a dispute. 201 = new case; 200 = the same submit was already received."""
    req = SubmitRequest(
        member_id=member_id,
        transaction_id=body.transaction_id,
        reason_code=body.reason_code,
        description=body.description,
        idempotency_key=body.idempotency_key,
        disputed_amount_paise=body.disputed_amount_paise,
        attachments=tuple(UploadedFile(a.filename, a.data_base64) for a in body.attachments),
    )
    try:
        result = service.submit_dispute(session, req, today, eligibility, tat, form)
        dispute = service.get_member_dispute(session, member_id, result.dispute.case_id)
    except CaseError as exc:
        return _error(exc)
    if not result.created:
        response.status_code = 200
    return _detail(session, dispute, today)


@router.get("/members/{member_id}/disputes", response_model=CaseListOut)
def list_disputes(member_id: int, session: Annotated[Session, Depends(get_session)]) -> CaseListOut:
    disputes = service.list_member_disputes(session, member_id)
    items = [CaseSummaryOut(**_summary(d)) for d in disputes]
    return CaseListOut(member_id=member_id, items=items)


@router.get(
    "/members/{member_id}/disputes/{case_id}", response_model=CaseDetailOut, responses=_ERRORS
)
def get_dispute(
    member_id: int,
    case_id: str,
    session: Annotated[Session, Depends(get_session)],
    today: Annotated[date, Depends(get_today)],
) -> CaseDetailOut | JSONResponse:
    try:
        return _detail(session, service.get_member_dispute(session, member_id, case_id), today)
    except CaseError as exc:
        return _error(exc)


@router.post(
    "/members/{member_id}/disputes/{case_id}/withdraw",
    response_model=CaseDetailOut,
    responses=_ERRORS,
)
def withdraw(
    member_id: int,
    case_id: str,
    session: Annotated[Session, Depends(get_session)],
    today: Annotated[date, Depends(get_today)],
) -> CaseDetailOut | JSONResponse:
    try:
        return _detail(session, service.withdraw_dispute(session, member_id, case_id), today)
    except CaseError as exc:
        return _error(exc)


class ReplyIn(BaseModel):
    message: str = Field(max_length=DESCRIPTION_HARD_MAX)
    attachments: list[AttachmentIn] = Field(default_factory=list)


@router.post(
    "/members/{member_id}/disputes/{case_id}/reply",
    response_model=CaseDetailOut,
    responses={**_ERRORS, 422: {"model": ErrorOut}},
)
def reply(
    member_id: int,
    case_id: str,
    body: ReplyIn,
    session: Annotated[Session, Depends(get_session)],
    today: Annotated[date, Depends(get_today)],
    form: Annotated[DisputeFormConfig, Depends(get_dispute_form_config)],
) -> CaseDetailOut | JSONResponse:
    """Answer the bank's request for information (only while the case is waiting for it)."""
    files = tuple(UploadedFile(a.filename, a.data_base64) for a in body.attachments)
    try:
        dispute = service.reply_to_info_request(
            session, member_id, case_id, body.message, files, form
        )
    except CaseError as exc:
        return _error(exc)
    return _detail(session, dispute, today)
