"""Customer case endpoints: file, list, view and withdraw a dispute.

The bank-side endpoints (queue, decide) arrive in step 6.
"""

from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from services.api.cases import service
from services.api.cases.service import CaseError, SubmitRequest
from services.api.db import get_session
from services.api.enums import ActorType, DisputeState, InstrumentType, ReasonCode
from services.api.models import AuditEvent, Dispute
from services.api.transactions import get_eligibility_config, get_today
from services.rules.config_loader import EligibilityConfig, TatConfig, tat_config

router = APIRouter(tags=["disputes"])

DESCRIPTION_MIN, DESCRIPTION_MAX = 10, 1000


def get_tat_config() -> TatConfig:
    return tat_config()


# --- shapes -------------------------------------------------------------------


class SubmitIn(BaseModel):
    transaction_id: int
    reason_code: ReasonCode
    description: str = Field(min_length=DESCRIPTION_MIN, max_length=DESCRIPTION_MAX)
    # A fresh random id (UUID) per filing, created by the app. A retry reuses it.
    idempotency_key: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    disputed_amount_paise: int | None = Field(default=None, gt=0)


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


class CaseDetailOut(CaseSummaryOut):
    description: str | None
    tier: int | None
    can_withdraw: bool
    timeline: list[TimelineEntryOut]


class CaseListOut(BaseModel):
    member_id: int
    items: list[CaseSummaryOut]


class ErrorOut(BaseModel):
    code: str
    message: str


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
        "created_at": d.created_at,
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
                TimelineEntryOut(state=state, at=ev.created_at, actor_type=ev.actor_type)
            )
    return entries


def _detail(session: Session, d: Dispute) -> CaseDetailOut:
    return CaseDetailOut(
        **_summary(d),
        description=d.customer_description,
        tier=d.tier,
        can_withdraw=service.can_withdraw(d),
        timeline=_timeline(service.state_history(session, d.case_id)),
    )


def _error(exc: CaseError) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={"code": exc.code, "message": exc.message})


_ERRORS = {404: {"model": ErrorOut}, 409: {"model": ErrorOut}}

# --- endpoints ----------------------------------------------------------------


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
) -> CaseDetailOut | JSONResponse:
    """File a dispute. 201 = new case; 200 = the same submit was already received."""
    req = SubmitRequest(member_id=member_id, **body.model_dump())
    try:
        result = service.submit_dispute(session, req, today, eligibility, tat)
        dispute = service.get_member_dispute(session, member_id, result.dispute.case_id)
    except CaseError as exc:
        return _error(exc)
    if not result.created:
        response.status_code = 200
    return _detail(session, dispute)


@router.get("/members/{member_id}/disputes", response_model=CaseListOut)
def list_disputes(member_id: int, session: Annotated[Session, Depends(get_session)]) -> CaseListOut:
    disputes = service.list_member_disputes(session, member_id)
    items = [CaseSummaryOut(**_summary(d)) for d in disputes]
    return CaseListOut(member_id=member_id, items=items)


@router.get(
    "/members/{member_id}/disputes/{case_id}", response_model=CaseDetailOut, responses=_ERRORS
)
def get_dispute(
    member_id: int, case_id: str, session: Annotated[Session, Depends(get_session)]
) -> CaseDetailOut | JSONResponse:
    try:
        return _detail(session, service.get_member_dispute(session, member_id, case_id))
    except CaseError as exc:
        return _error(exc)


@router.post(
    "/members/{member_id}/disputes/{case_id}/withdraw",
    response_model=CaseDetailOut,
    responses=_ERRORS,
)
def withdraw(
    member_id: int, case_id: str, session: Annotated[Session, Depends(get_session)]
) -> CaseDetailOut | JSONResponse:
    try:
        return _detail(session, service.withdraw_dispute(session, member_id, case_id))
    except CaseError as exc:
        return _error(exc)
