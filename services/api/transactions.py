"""GET /members/{id}/transactions: one list across credit card, debit card and UPI.

Newest first; filter by instrument type; search by merchant name or amount; cursor pagination.
This sprint the API reads the seeded database directly (the mocks will become the source later).
"""

import base64
import binascii
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.orm import Session, joinedload

from services.api.db import get_session
from services.api.enums import InstrumentType, RefundStatus, TxnStatus
from services.api.models import Dispute, Instrument, Member, Merchant, Transaction
from services.rules.config_loader import EligibilityConfig, eligibility_config
from services.rules.eligibility import (
    Eligibility,
    TxnFacts,
    decide_eligibility,
    is_active_case,
)
from services.settings import get_settings

router = APIRouter(tags=["transactions"])

DEFAULT_LIMIT = 20
MAX_LIMIT = 100


# --- response shapes ----------------------------------------------------------


class InstrumentOut(BaseModel):
    id: int
    type: InstrumentType
    label: str
    masked_id: str


class MerchantOut(BaseModel):
    id: int
    name: str


class EligibilityOut(BaseModel):
    status: Eligibility
    refunded_on: date | None = None
    case_id: str | None = None


class TransactionOut(BaseModel):
    id: int
    txn_date: date
    amount_paise: int
    currency: str
    status: TxnStatus
    refund_status: RefundStatus
    refunded_on: date | None
    rrn_or_utr: str
    merchant: MerchantOut
    instrument: InstrumentOut
    dispute_eligibility: EligibilityOut


class TransactionPage(BaseModel):
    member_id: int
    items: list[TransactionOut]
    next_cursor: str | None


# --- dependencies (overridable in tests) --------------------------------------


def get_today() -> date:
    return get_settings().today()


def get_eligibility_config() -> EligibilityConfig:
    return eligibility_config()


# --- cursor -------------------------------------------------------------------


def encode_cursor(txn: Transaction) -> str:
    raw = f"{txn.txn_date.isoformat()}|{txn.id}"
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[date, int]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        day, txn_id = base64.urlsafe_b64decode(padded).decode().split("|")
        return date.fromisoformat(day), int(txn_id)
    except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=400, detail="invalid cursor") from exc


# --- search -------------------------------------------------------------------

_AMOUNT = re.compile(r"^₹?\s*([\d,]+(?:\.\d{1,2})?)$")


def parse_amount_paise(q: str) -> int | None:
    """'486', '₹2,340', '10,000.00', '380.5' -> paise. None if q is not an amount."""
    m = _AMOUNT.match(q.strip())
    if not m:
        return None
    try:
        return int(Decimal(m.group(1).replace(",", "")) * 100)
    except InvalidOperation:
        return None


def _apply_search(stmt: Select, q: str) -> Select:
    term = q.strip()
    if not term:
        return stmt
    conditions = [func.lower(Merchant.name).contains(term.lower(), autoescape=True)]
    paise = parse_amount_paise(term)
    if paise is not None:
        conditions.append(Transaction.amount_paise == paise)
    return stmt.where(or_(*conditions))


# --- endpoint -----------------------------------------------------------------


@router.get("/members/{member_id}/transactions", response_model=TransactionPage)
def list_transactions(
    member_id: int,
    session: Annotated[Session, Depends(get_session)],
    today: Annotated[date, Depends(get_today)],
    config: Annotated[EligibilityConfig, Depends(get_eligibility_config)],
    instrument: Annotated[InstrumentType | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=60)] = None,
    cursor: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
) -> TransactionPage:
    if session.get(Member, member_id) is None:
        raise HTTPException(status_code=404, detail="member not found")

    stmt = (
        select(Transaction)
        .join(Instrument)
        .join(Merchant)
        .where(Instrument.member_id == member_id)
        .options(joinedload(Transaction.instrument), joinedload(Transaction.merchant))
        .order_by(Transaction.txn_date.desc(), Transaction.id.desc())
        .limit(limit + 1)
    )
    if instrument is not None:
        stmt = stmt.where(Instrument.type == instrument)
    if q:
        stmt = _apply_search(stmt, q)
    if cursor:
        day, txn_id = decode_cursor(cursor)
        stmt = stmt.where(
            or_(
                Transaction.txn_date < day,
                and_(Transaction.txn_date == day, Transaction.id < txn_id),
            )
        )

    rows = list(session.scalars(stmt).unique())
    page, has_more = rows[:limit], len(rows) > limit
    open_cases = _open_cases(session, [t.id for t in page])
    items = [_to_out(t, open_cases.get(t.id), today, config) for t in page]
    return TransactionPage(
        member_id=member_id,
        items=items,
        next_cursor=encode_cursor(page[-1]) if has_more else None,
    )


@router.get("/members/{member_id}/transactions/{txn_id}", response_model=TransactionOut)
def get_transaction(
    member_id: int,
    txn_id: int,
    session: Annotated[Session, Depends(get_session)],
    today: Annotated[date, Depends(get_today)],
    config: Annotated[EligibilityConfig, Depends(get_eligibility_config)],
) -> TransactionOut:
    """One of the member's transactions, with its dispute eligibility (for the dispute form)."""
    txn = session.scalar(
        select(Transaction)
        .join(Instrument)
        .where(Transaction.id == txn_id, Instrument.member_id == member_id)
        .options(joinedload(Transaction.instrument), joinedload(Transaction.merchant))
    )
    if txn is None:
        raise HTTPException(status_code=404, detail="transaction not found")
    return _to_out(txn, _open_cases(session, [txn.id]).get(txn.id), today, config)


def _open_cases(session: Session, txn_ids: list[int]) -> dict[int, str]:
    if not txn_ids:
        return {}
    disputes = session.scalars(select(Dispute).where(Dispute.transaction_id.in_(txn_ids)))
    return {d.transaction_id: d.case_id for d in disputes if is_active_case(d.state)}


def _to_out(
    t: Transaction, open_case_id: str | None, today: date, config: EligibilityConfig
) -> TransactionOut:
    facts = TxnFacts(
        instrument_type=t.instrument.type,
        txn_date=t.txn_date,
        status=t.status,
        refund_status=t.refund_status,
        refunded_on=t.refunded_on,
        open_case_id=open_case_id,
    )
    result = decide_eligibility(facts, today, config)
    return TransactionOut(
        id=t.id,
        txn_date=t.txn_date,
        amount_paise=t.amount_paise,
        currency=t.currency,
        status=t.status,
        refund_status=t.refund_status,
        refunded_on=t.refunded_on,
        rrn_or_utr=t.rrn_or_utr,
        merchant=MerchantOut(id=t.merchant.id, name=t.merchant.name),
        instrument=InstrumentOut(
            id=t.instrument.id,
            type=t.instrument.type,
            label=t.instrument.label,
            masked_id=t.instrument.masked_id,
        ),
        dispute_eligibility=EligibilityOut(
            status=result.status, refunded_on=result.refunded_on, case_id=result.case_id
        ),
    )
