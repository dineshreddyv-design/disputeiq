"""Response shapes of the mock bank systems. Card numbers appear masked to last 4 only."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel


class Money(BaseModel):
    value_paise: int
    currency: str


class MerchantInfo(BaseModel):
    name: str
    mcc: str
    acquirer: str


class Refund(BaseModel):
    status: Literal["NONE", "PENDING", "PARTIAL", "FULL"]
    refunded_on: date | None


class CardInfo(BaseModel):
    masked_pan: str
    network: str | None
    product: Literal["CREDIT", "DEBIT"]


class CardLedgerTxn(BaseModel):
    txn_id: int
    card: CardInfo
    merchant: MerchantInfo
    amount: Money
    rrn: str
    auth_code: str
    status: Literal["AUTHORIZED", "SETTLED", "FAILED", "REVERSED"]
    authorized_at: datetime
    cleared_at: datetime | None
    settled_at: datetime | None
    refund: Refund


class CardLedgerResponse(BaseModel):
    system: Literal["card-ledger"] = "card-ledger"
    member_id: int
    count: int
    transactions: list[CardLedgerTxn]


class UpiTxn(BaseModel):
    txn_id: int
    payer_vpa: str
    payee_vpa: str
    payee: MerchantInfo
    amount: Money
    utr: str
    status: Literal["SUCCESS", "FAILED", "PENDING", "REVERSED"]
    failure_reason: str | None
    initiated_at: datetime
    completed_at: datetime | None
    refund: Refund


class CbsResponse(BaseModel):
    system: Literal["cbs"] = "cbs"
    member_id: int
    count: int
    transactions: list[UpiTxn]
