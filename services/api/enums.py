"""Fixed vocabularies shared by models, rules and API. Stored as text + CHECK (portable)."""

from enum import StrEnum


class InstrumentType(StrEnum):
    CREDIT_CARD = "CREDIT_CARD"
    DEBIT_CARD = "DEBIT_CARD"
    UPI = "UPI"


class TxnStatus(StrEnum):
    AUTHORIZED = "AUTHORIZED"  # not yet settled
    SETTLED = "SETTLED"
    FAILED = "FAILED"  # money debited but the transaction failed
    REVERSED = "REVERSED"


class RefundStatus(StrEnum):
    NONE = "NONE"
    PENDING = "PENDING"  # merchant says cancelled, refund not received yet
    PARTIAL = "PARTIAL"
    FULL = "FULL"


class ReasonCode(StrEnum):
    FAILED_TXN = "FAILED_TXN"
    CREDIT_NOT_PROCESSED = "CREDIT_NOT_PROCESSED"
    NOT_RECEIVED = "NOT_RECEIVED"
    DUPLICATE_OR_WRONG_AMOUNT = "DUPLICATE_OR_WRONG_AMOUNT"
    RECURRING_AFTER_CANCEL = "RECURRING_AFTER_CANCEL"


class DisputeState(StrEnum):
    SUBMITTED = "SUBMITTED"
    TRIAGED = "TRIAGED"
    INVESTIGATING = "INVESTIGATING"
    AWAITING_MERCHANT = "AWAITING_MERCHANT"
    AWAITING_NETWORK = "AWAITING_NETWORK"
    AWAITING_CUSTOMER = "AWAITING_CUSTOMER"
    DECISION_PENDING = "DECISION_PENDING"
    APPROVED = "APPROVED"
    DECLINED = "DECLINED"
    CLOSED = "CLOSED"
    WITHDRAWN = "WITHDRAWN"
    REOPENED = "REOPENED"


class ActorType(StrEnum):
    MEMBER = "MEMBER"
    AGENT = "AGENT"
    RULES = "RULES"
    HUMAN = "HUMAN"
    SYSTEM = "SYSTEM"
