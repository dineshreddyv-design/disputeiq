"""MOCK ledger credits: card-ledger (credit and debit cards) and core banking (UPI).

Only services/payments calls these. Like a real bank system, each ledger refuses to post the same
idempotency key twice: a repeat returns the original posting (200) instead of a new one (201).
"""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from services.api.db import get_session
from services.api.enums import InstrumentType, Ledger
from services.api.models import Instrument, LedgerPosting, Transaction

LEDGER_INSTRUMENTS = {
    Ledger.CARD: frozenset({InstrumentType.CREDIT_CARD, InstrumentType.DEBIT_CARD}),
    Ledger.CBS: frozenset({InstrumentType.UPI}),
}
_REFERENCE_PREFIX = {Ledger.CARD: "CL", Ledger.CBS: "CB"}


class CreditIn(BaseModel):
    idempotency_key: str = Field(min_length=1, max_length=64)
    case_id: str = Field(min_length=1, max_length=24)
    transaction_id: int = Field(ge=1)
    amount_paise: int = Field(gt=0)


class PostingOut(BaseModel):
    posting_id: int
    ledger: Ledger
    reference: str
    case_id: str
    transaction_id: int
    amount_paise: int
    replayed: bool  # True when this key was posted before and the original is returned


def _router(ledger: Ledger, prefix: str, tag: str) -> APIRouter:
    router = APIRouter(prefix=prefix, tags=[tag])

    @router.post("/credits", response_model=PostingOut, status_code=status.HTTP_201_CREATED)
    def post_credit(
        body: CreditIn, response: Response, session: Session = Depends(get_session)
    ) -> PostingOut:
        existing = _by_key(session, body.idempotency_key)
        if existing is None:
            _check_transaction(session, ledger, body.transaction_id)
            try:
                return _out(_insert(session, ledger, body), replayed=False)
            except IntegrityError:  # the same key raced in: return the winner
                session.rollback()
                existing = _by_key(session, body.idempotency_key)
                if existing is None:
                    raise
        _same_or_conflict(existing, ledger, body)
        response.status_code = status.HTTP_200_OK
        return _out(existing, replayed=True)

    return router


def _by_key(session: Session, key: str) -> LedgerPosting | None:
    return session.scalar(select(LedgerPosting).where(LedgerPosting.idempotency_key == key))


def _check_transaction(session: Session, ledger: Ledger, txn_id: int) -> None:
    kind = session.scalar(select(Instrument.type).join(Transaction).where(Transaction.id == txn_id))
    if kind is None:
        raise HTTPException(status_code=404, detail="transaction not found")
    if kind not in LEDGER_INSTRUMENTS[ledger]:
        raise HTTPException(status_code=422, detail=f"{kind} transactions are not on this ledger")


def _insert(session: Session, ledger: Ledger, body: CreditIn) -> LedgerPosting:
    posting = LedgerPosting(
        ledger=ledger,
        idempotency_key=body.idempotency_key,
        reference=f"PENDING-{body.idempotency_key}"[:32],  # replaced once the id is known
        case_id=body.case_id,
        transaction_id=body.transaction_id,
        amount_paise=body.amount_paise,
    )
    session.add(posting)
    session.flush()
    posting.reference = f"{_REFERENCE_PREFIX[ledger]}{posting.id:010d}"
    session.commit()
    return posting


def _same_or_conflict(existing: LedgerPosting, ledger: Ledger, body: CreditIn) -> None:
    same = (
        existing.ledger is ledger
        and existing.case_id == body.case_id
        and existing.transaction_id == body.transaction_id
        and existing.amount_paise == body.amount_paise
    )
    if not same:
        raise HTTPException(
            status_code=409, detail="idempotency key already used for another credit"
        )


def _out(p: LedgerPosting, *, replayed: bool) -> PostingOut:
    return PostingOut(
        posting_id=p.id,
        ledger=p.ledger,
        reference=p.reference,
        case_id=p.case_id,
        transaction_id=p.transaction_id,
        amount_paise=p.amount_paise,
        replayed=replayed,
    )


card_ledger_credits = _router(Ledger.CARD, "/card-ledger", "card-ledger")
cbs_credits = _router(Ledger.CBS, "/cbs", "cbs")
