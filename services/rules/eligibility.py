"""Can the member dispute this transaction? Pure function: no I/O, config passed in.

Order of checks (first match wins):
1. DISPUTE_OPEN  - a dispute on this transaction is still active (shows the case id)
2. REFUNDED      - fully refunded or reversed (shows the refund date when known)
3. NOT_SETTLED   - still only authorised; nothing to dispute yet
4. TOO_OLD       - older than the dispute window for its instrument type (config)
5. ELIGIBLE      - everything else, including failed payments and pending/partial refunds
"""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from services.api.enums import DisputeState, InstrumentType, RefundStatus, TxnStatus
from services.rules.config_loader import EligibilityConfig

# A case in one of these states no longer blocks a new dispute on the same transaction.
FINISHED_STATES = frozenset({DisputeState.CLOSED, DisputeState.WITHDRAWN})


class Eligibility(StrEnum):
    ELIGIBLE = "ELIGIBLE"
    REFUNDED = "REFUNDED"
    DISPUTE_OPEN = "DISPUTE_OPEN"
    TOO_OLD = "TOO_OLD"
    NOT_SETTLED = "NOT_SETTLED"


@dataclass(frozen=True)
class TxnFacts:
    instrument_type: InstrumentType
    txn_date: date
    status: TxnStatus
    refund_status: RefundStatus
    refunded_on: date | None
    open_case_id: str | None  # case id of an active dispute, if any


@dataclass(frozen=True)
class EligibilityResult:
    status: Eligibility
    refunded_on: date | None = None
    case_id: str | None = None


def is_active_case(state: DisputeState) -> bool:
    return state not in FINISHED_STATES


def decide_eligibility(
    facts: TxnFacts, today: date, config: EligibilityConfig
) -> EligibilityResult:
    if facts.open_case_id:
        return EligibilityResult(Eligibility.DISPUTE_OPEN, case_id=facts.open_case_id)
    if facts.refund_status is RefundStatus.FULL or facts.status is TxnStatus.REVERSED:
        return EligibilityResult(Eligibility.REFUNDED, refunded_on=facts.refunded_on)
    if facts.status is TxnStatus.AUTHORIZED:
        return EligibilityResult(Eligibility.NOT_SETTLED)
    if (today - facts.txn_date).days > config.window_for(facts.instrument_type):
        return EligibilityResult(Eligibility.TOO_OLD)
    return EligibilityResult(Eligibility.ELIGIBLE)
