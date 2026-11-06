"""Mock card ledger: credit and debit card transactions as a card management system reports them."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from services.api.db import get_session
from services.api.enums import InstrumentType, TxnStatus
from services.api.models import Transaction
from services.mocks import clock
from services.mocks.repo import member_transactions
from services.mocks.schemas import (
    CardInfo,
    CardLedgerResponse,
    CardLedgerTxn,
    MerchantInfo,
    Money,
    Refund,
)

router = APIRouter(prefix="/card-ledger", tags=["card-ledger"])

_CARD_TYPES = (InstrumentType.CREDIT_CARD, InstrumentType.DEBIT_CARD)
_PRODUCT = {InstrumentType.CREDIT_CARD: "CREDIT", InstrumentType.DEBIT_CARD: "DEBIT"}


@router.get("/transactions", response_model=CardLedgerResponse)
def list_card_transactions(
    member_id: int = Query(..., ge=1), session: Session = Depends(get_session)
) -> CardLedgerResponse:
    txns = [_to_card_txn(t) for t in member_transactions(session, member_id, _CARD_TYPES)]
    return CardLedgerResponse(member_id=member_id, count=len(txns), transactions=txns)


def _to_card_txn(t: Transaction) -> CardLedgerTxn:
    settled = t.status in (TxnStatus.SETTLED, TxnStatus.REVERSED)
    return CardLedgerTxn(
        txn_id=t.id,
        card=CardInfo(
            masked_pan=t.instrument.masked_id,
            network=t.instrument.network,
            product=_PRODUCT[t.instrument.type],
        ),
        merchant=MerchantInfo(
            name=t.merchant.name, mcc=t.merchant.mcc, acquirer=t.merchant.acquirer
        ),
        amount=Money(value_paise=t.amount_paise, currency=t.currency),
        rrn=t.rrn_or_utr,
        auth_code=clock.auth_code(t.id),
        status=t.status.value,
        authorized_at=clock.event_time(t.id, t.txn_date),
        cleared_at=clock.card_cleared_at(t.txn_date) if settled else None,
        settled_at=clock.card_settled_at(t.txn_date) if settled else None,
        refund=Refund(status=t.refund_status.value, refunded_on=t.refunded_on),
    )
