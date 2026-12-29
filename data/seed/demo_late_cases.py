"""Two demo cases that were resolved late, for the compensation demo (Priya S.).

The demo date is pinned, so nothing filed in a demo ever becomes late. These are already approved
and refunded; the deadline job does the rest:
- 6 days late: ₹600, paid automatically.
- 35 days late: ₹3,500, above the automatic limit, so an analyst approves it.

Kept apart from load.py: rows are only ever added, never changed, and only if the case is not there
yet, so running seed.ps1 again can't touch cases filed in a demo. They belong to Priya because one
more dispute for Rahul would set off his repeat-disputer rule early.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.api.enums import (
    ActorType,
    CreditStatus,
    CreditType,
    DisputeState,
    Ledger,
    ReasonCode,
    TxnStatus,
)
from services.api.models import AuditEvent, Credit, Dispute, LedgerPosting, Merchant, Transaction

PRIYA, PRIYA_UPI = 2, 5
ANALYST = "analyst:a.rao"
S = DisputeState


@dataclass(frozen=True)
class LateCase:
    case_id: str  # below the numbers the app hands out
    txn_id: int  # far above the generated ids, so the two can never clash
    merchant: str
    rupees: int
    paid_on: date
    filed_on: date
    due_on: date
    refunded_on: date


LATE_AUTO = LateCase("DSP-2026-001041", 900_001, "IRCTC", 1450, date(2026, 10, 23),
                     date(2026, 10, 24), date(2026, 10, 29), date(2026, 11, 4))  # fmt: skip
LATE_ANALYST = LateCase("DSP-2026-001040", 900_002, "Flipkart", 2799, date(2026, 9, 23),
                        date(2026, 9, 24), date(2026, 9, 29), date(2026, 11, 3))  # fmt: skip


def load_late_cases(session: Session) -> int:
    """Add the late cases that are missing. Returns how many were added."""
    added = 0
    for case in (LATE_ANALYST, LATE_AUTO):
        if session.scalar(select(Dispute.id).where(Dispute.case_id == case.case_id)) is None:
            _add(session, case)
            added += 1
    session.commit()
    return added


def _at(day: date, hour: int) -> datetime:
    return datetime.combine(day, time(hour), tzinfo=UTC)


def _add(session: Session, c: LateCase) -> None:
    paise = c.rupees * 100
    merchant_id = session.scalars(select(Merchant.id).where(Merchant.name == c.merchant)).one()
    session.add(
        Transaction(
            id=c.txn_id, instrument_id=PRIYA_UPI, merchant_id=merchant_id, amount_paise=paise,
            txn_date=c.paid_on, status=TxnStatus.FAILED,
            rrn_or_utr=f"6{c.paid_on.timetuple().tm_yday:03d}{c.txn_id:08d}",
        )
    )  # fmt: skip
    session.flush()
    dispute = Dispute(
        case_id=c.case_id, transaction_id=c.txn_id, member_id=PRIYA,
        reason_code=ReasonCode.FAILED_TXN, tier=2, state=S.APPROVED, tat_due_date=c.due_on,
        submitted_on=c.filed_on, disputed_amount_paise=paise, credited_amount_paise=paise,
        customer_description="The UPI payment failed but the money left my account.",
        created_at=_at(c.filed_on, 5), updated_at=_at(c.refunded_on, 6),
    )  # fmt: skip
    session.add(dispute)
    session.flush()
    key, reference = f"{c.case_id}:{CreditType.DISPUTE_APPROVED.value}", f"CBDEMO{c.txn_id}"
    session.add(
        Credit(
            idempotency_key=key, dispute_id=dispute.id, credit_type=CreditType.DISPUTE_APPROVED,
            amount_paise=paise, status=CreditStatus.POSTED, ledger=Ledger.CBS,
            ledger_reference=reference, requested_by_type=ActorType.HUMAN, requested_by=ANALYST,
            business_date=c.refunded_on, created_at=_at(c.refunded_on, 6),
            posted_at=_at(c.refunded_on, 6), posted_on=c.refunded_on,
        )
    )  # fmt: skip
    session.add(
        LedgerPosting(
            ledger=Ledger.CBS, idempotency_key=key, reference=reference, case_id=c.case_id,
            transaction_id=c.txn_id, amount_paise=paise, posted_at=_at(c.refunded_on, 6),
        )
    )  # fmt: skip
    _history(session, c)


def _history(session: Session, c: LateCase) -> None:
    steps = (
        (_at(c.filed_on, 5), ActorType.MEMBER, f"member:{PRIYA}", "CASE_SUBMITTED",
         {"state": S.SUBMITTED.value}),
        (_at(c.filed_on, 6), ActorType.RULES, "rules", "STATE_CHANGED",
         {"from": S.SUBMITTED.value, "to": S.TRIAGED.value}),
        (_at(c.filed_on, 7), ActorType.RULES, "rules", "STATE_CHANGED",
         {"from": S.TRIAGED.value, "to": S.DECISION_PENDING.value}),
        (_at(c.refunded_on, 7), ActorType.HUMAN, ANALYST, "STATE_CHANGED",
         {"from": S.DECISION_PENDING.value, "to": S.APPROVED.value}),
    )  # fmt: skip
    for at, actor_type, actor_id, action, outputs in steps:
        session.add(
            AuditEvent(
                case_id=c.case_id, actor_type=actor_type, actor_id=actor_id, action=action,
                inputs={}, outputs=outputs, rationale="Synthetic seed data", created_at=at,
            )
        )  # fmt: skip
