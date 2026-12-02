"""SQLAlchemy models. Money is integer paise. Card numbers are never stored: only a masked id."""

import re
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from services.api.db import Base
from services.api.enums import (
    ActorType,
    DisputeState,
    InstrumentType,
    ReasonCode,
    RefundStatus,
    TxnStatus,
)

# Masked ids keep at most 4 digits in total (the last 4). Catches spaced/dashed card numbers
# and phone-number UPI handles.
_DIGIT = re.compile(r"\d")
_MAX_DIGITS = 4


def _now() -> datetime:
    return datetime.now(UTC)


def _enum(cls: type, name: str) -> SAEnum:
    # VARCHAR + CHECK constraint: portable between SQLite and Postgres.
    return SAEnum(
        cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=32,
        values_callable=lambda e: [m.value for m in e],
    )


class Member(Base):
    __tablename__ = "members"

    id: Mapped[int] = mapped_column(primary_key=True)
    display_name: Mapped[str] = mapped_column(String(80))
    account_opened_on: Mapped[date] = mapped_column(Date)
    fraud_flag: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    instruments: Mapped[list["Instrument"]] = relationship(back_populates="member")


class Instrument(Base):
    __tablename__ = "instruments"

    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"), index=True)
    type: Mapped[InstrumentType] = mapped_column(_enum(InstrumentType, "instrument_type"))
    masked_id: Mapped[str] = mapped_column(String(40))  # "••8812" or a synthetic UPI handle
    network: Mapped[str | None] = mapped_column(String(20))  # VISA, MASTERCARD, RUPAY, NPCI
    label: Mapped[str] = mapped_column(String(40))  # "Credit card", "Debit card", "UPI"

    member: Mapped[Member] = relationship(back_populates="instruments")

    @validates("masked_id")
    def _no_full_numbers(self, _key: str, value: str) -> str:
        if len(_DIGIT.findall(value)) > _MAX_DIGITS:
            raise ValueError("masked_id must not contain a card or account number (last 4 only)")
        return value


class Merchant(Base):
    __tablename__ = "merchants"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    mcc: Mapped[str] = mapped_column(String(4))
    acquirer: Mapped[str] = mapped_column(String(60))


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (CheckConstraint("amount_paise > 0", name="ck_txn_amount_positive"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id"), index=True)
    merchant_id: Mapped[int] = mapped_column(ForeignKey("merchants.id"), index=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    txn_date: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[TxnStatus] = mapped_column(_enum(TxnStatus, "txn_status"))
    rrn_or_utr: Mapped[str] = mapped_column(String(22), unique=True)  # RRN (cards) / UTR (UPI)
    refund_status: Mapped[RefundStatus] = mapped_column(
        _enum(RefundStatus, "refund_status"), default=RefundStatus.NONE
    )
    refunded_on: Mapped[date | None] = mapped_column(Date)

    instrument: Mapped[Instrument] = relationship()
    merchant: Mapped[Merchant] = relationship()
    disputes: Mapped[list["Dispute"]] = relationship(back_populates="transaction")


class Dispute(Base):
    __tablename__ = "disputes"
    __table_args__ = (
        CheckConstraint("disputed_amount_paise > 0", name="ck_dispute_amount_positive"),
        CheckConstraint("credited_amount_paise >= 0", name="ck_dispute_credit_nonneg"),
        CheckConstraint("tier IS NULL OR tier BETWEEN 0 AND 3", name="ck_dispute_tier_range"),
        UniqueConstraint("idempotency_key", name="uq_disputes_idempotency_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[str] = mapped_column(String(24), unique=True)  # "DSP-2026-000123"
    transaction_id: Mapped[int] = mapped_column(ForeignKey("transactions.id"), index=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"), index=True)
    reason_code: Mapped[ReasonCode] = mapped_column(_enum(ReasonCode, "reason_code"))
    tier: Mapped[int | None] = mapped_column(Integer)  # set by rules at triage
    state: Mapped[DisputeState] = mapped_column(
        _enum(DisputeState, "dispute_state"), default=DisputeState.SUBMITTED, index=True
    )
    tat_due_date: Mapped[date] = mapped_column(Date)
    disputed_amount_paise: Mapped[int] = mapped_column(BigInteger)
    credited_amount_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    customer_description: Mapped[str | None] = mapped_column(Text)  # masked before saving
    # Client-generated key for "Submit": a retry with the same key returns the same case.
    idempotency_key: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    transaction: Mapped[Transaction] = relationship(back_populates="disputes")


class AuditEvent(Base):
    """Append-only. Database triggers block UPDATE/DELETE; see also services/api/audit.py."""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[str | None] = mapped_column(String(24), index=True)
    actor_type: Mapped[ActorType] = mapped_column(_enum(ActorType, "actor_type"))
    actor_id: Mapped[str] = mapped_column(String(60))
    action: Mapped[str] = mapped_column(String(60))
    inputs: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    outputs: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    rationale: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
