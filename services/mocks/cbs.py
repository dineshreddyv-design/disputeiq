"""Mock core banking system (CBS): UPI debits from the member's account, with NPCI UTRs."""

import re

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from services.api.db import get_session
from services.api.enums import InstrumentType, TxnStatus
from services.api.models import Merchant, Transaction
from services.mocks import clock
from services.mocks.repo import member_transactions
from services.mocks.schemas import CbsResponse, MerchantInfo, Money, Refund, UpiTxn

router = APIRouter(prefix="/cbs", tags=["cbs"])

_UPI_STATUS = {
    TxnStatus.SETTLED: "SUCCESS",
    TxnStatus.FAILED: "FAILED",
    TxnStatus.AUTHORIZED: "PENDING",
    TxnStatus.REVERSED: "REVERSED",
}
_FAILED_REASON = "Debited from payer; payee bank did not confirm credit"


@router.get("/transactions", response_model=CbsResponse)
def list_upi_transactions(
    member_id: int = Query(..., ge=1), session: Session = Depends(get_session)
) -> CbsResponse:
    txns = [_to_upi_txn(t) for t in member_transactions(session, member_id, (InstrumentType.UPI,))]
    return CbsResponse(member_id=member_id, count=len(txns), transactions=txns)


def payee_vpa(merchant: Merchant) -> str:
    """Synthetic merchant UPI handle, e.g. 'bigbasket@mockupi'."""
    return f"{re.sub(r'[^a-z0-9]', '', merchant.name.lower())}@mockupi"


def _to_upi_txn(t: Transaction) -> UpiTxn:
    status = _UPI_STATUS[t.status]
    initiated = clock.event_time(t.id, t.txn_date)
    return UpiTxn(
        txn_id=t.id,
        payer_vpa=t.instrument.masked_id,
        payee_vpa=payee_vpa(t.merchant),
        payee=MerchantInfo(name=t.merchant.name, mcc=t.merchant.mcc, acquirer=t.merchant.acquirer),
        amount=Money(value_paise=t.amount_paise, currency=t.currency),
        utr=t.rrn_or_utr,
        status=status,
        failure_reason=_FAILED_REASON if status == "FAILED" else None,
        initiated_at=initiated,
        completed_at=clock.upi_completed_at(initiated) if status != "PENDING" else None,
        refund=Refund(status=t.refund_status.value, refunded_on=t.refunded_on),
    )
