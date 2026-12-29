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
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    event,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from services.api.db import Base
from services.api.enums import (
    ActorType,
    CreditStatus,
    CreditType,
    DisputeState,
    InstrumentType,
    Ledger,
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
        UniqueConstraint("active_transaction_id", name="uq_disputes_one_active_per_txn"),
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
    # The business date of submission ("today" when filed; DEMO_TODAY in demos). Daily counts
    # (merchant guard, repeat disputer) use this, not created_at.
    submitted_on: Mapped[date] = mapped_column(Date, index=True)
    disputed_amount_paise: Mapped[int] = mapped_column(BigInteger)
    credited_amount_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    customer_description: Mapped[str | None] = mapped_column(Text)  # masked before saving
    # Client-generated key for "Submit": a retry with the same key returns the same case.
    idempotency_key: Mapped[str | None] = mapped_column(String(64))
    # The transaction id while this case is active, NULL once it is finished (closed or withdrawn).
    # Unique, so the database itself refuses a second active dispute on one payment, even when two
    # submits race. Kept in step with `state` automatically (see _sync_active_transaction).
    active_transaction_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    transaction: Mapped[Transaction] = relationship(back_populates="disputes")
    attachments: Mapped[list["Attachment"]] = relationship(
        back_populates="dispute", order_by="Attachment.id"
    )


class Attachment(Base):
    """A file the member added when filing (receipt, screenshot). Data only: never instructions.

    `content_type` is what the server detected from the file's first bytes, not what the browser
    claimed. `filename` is cleaned of any folder path and odd characters before saving.
    """

    __tablename__ = "attachments"
    __table_args__ = (CheckConstraint("size_bytes > 0", name="ck_attachment_size_positive"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    dispute_id: Mapped[int] = mapped_column(ForeignKey("disputes.id"), index=True)
    filename: Mapped[str] = mapped_column(String(120))
    content_type: Mapped[str] = mapped_column(String(60))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    data: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    dispute: Mapped[Dispute] = relationship(back_populates="attachments")


class DecisionProposal(Base):
    """Maker-checker: a decision one analyst proposed, waiting for a second, different analyst.

    At most one per case. Removed when the decision is carried out or sent back; the audit log
    keeps the full history (APPROVAL_PROPOSED / DECLINE_PROPOSED / PROPOSAL_SENT_BACK).
    """

    __tablename__ = "decision_proposals"
    __table_args__ = (
        UniqueConstraint("dispute_id", name="uq_proposal_dispute"),
        CheckConstraint("decision IN ('APPROVE', 'DECLINE')", name="ck_proposal_decision"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    dispute_id: Mapped[int] = mapped_column(ForeignKey("disputes.id"))
    decision: Mapped[str] = mapped_column(String(10))
    decline_reason: Mapped[str | None] = mapped_column(String(40))
    note: Mapped[str | None] = mapped_column(Text)  # masked before saving
    proposed_by: Mapped[str] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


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


class Credit(Base):
    """A credit to a member, written only by services/payments.

    `idempotency_key` is "<case_id>:<credit_type>": the unique constraint means a case can never get
    the same kind of credit twice, however often a request is retried. Refused requests are not
    stored here (only in the audit log), so a refusal never blocks a later, valid request.
    """

    __tablename__ = "credits"
    __table_args__ = (
        CheckConstraint("amount_paise > 0", name="ck_credit_amount_positive"),
        UniqueConstraint("idempotency_key", name="uq_credits_idempotency_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(64))
    dispute_id: Mapped[int] = mapped_column(ForeignKey("disputes.id"), index=True)
    credit_type: Mapped[CreditType] = mapped_column(_enum(CreditType, "credit_type"))
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[CreditStatus] = mapped_column(_enum(CreditStatus, "credit_status"))
    ledger: Mapped[Ledger] = mapped_column(_enum(Ledger, "ledger"))
    ledger_reference: Mapped[str | None] = mapped_column(String(32))
    requested_by_type: Mapped[ActorType] = mapped_column(_enum(ActorType, "actor_type"))
    requested_by: Mapped[str] = mapped_column(String(60))
    business_date: Mapped[date] = mapped_column(Date, index=True)  # "today" when requested
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    posted_on: Mapped[date | None] = mapped_column(Date)  # business date the ledger confirmed it

    dispute: Mapped[Dispute] = relationship()


class AutoCreditBudgetDay(Base):
    """Tier 0 money credited per business day, all members together (the daily budget).

    Taken with one conditional UPDATE, so two requests at the same moment cannot overspend it.
    """

    __tablename__ = "auto_credit_budget_days"
    __table_args__ = (CheckConstraint("used_paise >= 0", name="ck_budget_used_nonneg"),)

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    used_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    # Automatic late-case compensation that day: its own limit (compensation.yaml), counted apart.
    compensation_used_paise: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")


class LedgerPosting(Base):
    """MOCK bank ledgers (card-ledger and CBS): credits as the bank system records them.

    Written only by the mock ledger endpoints, which payments calls. The ledger also refuses to
    post the same idempotency key twice: a second guard behind the credits table.
    """

    __tablename__ = "mock_ledger_postings"
    __table_args__ = (
        CheckConstraint("amount_paise > 0", name="ck_posting_amount_positive"),
        UniqueConstraint("idempotency_key", name="uq_posting_idempotency_key"),
        UniqueConstraint("reference", name="uq_posting_reference"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ledger: Mapped[Ledger] = mapped_column(_enum(Ledger, "ledger"))
    idempotency_key: Mapped[str] = mapped_column(String(64))
    reference: Mapped[str] = mapped_column(String(32))
    case_id: Mapped[str] = mapped_column(String(24), index=True)
    transaction_id: Mapped[int] = mapped_column(ForeignKey("transactions.id"))
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    posted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


@event.listens_for(Dispute, "before_insert")
@event.listens_for(Dispute, "before_update")
def _sync_active_transaction(_mapper: Any, _conn: Any, dispute: Dispute) -> None:
    from services.rules.eligibility import is_active_case

    state = DisputeState(dispute.state or DisputeState.SUBMITTED)  # None: the column default
    dispute.active_transaction_id = dispute.transaction_id if is_active_case(state) else None
