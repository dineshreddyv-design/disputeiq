"""The one place that allows or refuses a change of case state (CLAUDE.md "Case states").

Main path:  SUBMITTED -> TRIAGED -> INVESTIGATING -> AWAITING_* -> DECISION_PENDING
            -> APPROVED | DECLINED -> CLOSED
Shortcuts:  TRIAGED -> APPROVED          (Tier 0: rules credit instantly, no investigation)
            TRIAGED -> DECISION_PENDING  (straight to a human)
Side exits: WITHDRAWN (member, any time before a decision); REOPENED (after DECLINED or CLOSED).

APPROVED and DECLINED are not reachable from SUBMITTED or INVESTIGATING directly: every decision
goes through triage or DECISION_PENDING, so rules and humans always get their say.
"""

from collections.abc import Mapping
from typing import Any

from sqlalchemy.orm import Session

from services.api.audit import record_event
from services.api.enums import ActorType, DisputeState
from services.api.models import Dispute

S = DisputeState

_BEFORE_DECISION = (S.WITHDRAWN,)  # the member may withdraw while the case is still open
_AWAITING = (S.AWAITING_MERCHANT, S.AWAITING_NETWORK, S.AWAITING_CUSTOMER)

ALLOWED: Mapping[DisputeState, frozenset[DisputeState]] = {
    S.SUBMITTED: frozenset({S.TRIAGED, *_BEFORE_DECISION}),
    S.TRIAGED: frozenset({S.INVESTIGATING, S.DECISION_PENDING, S.APPROVED, *_BEFORE_DECISION}),
    S.INVESTIGATING: frozenset({*_AWAITING, S.DECISION_PENDING, *_BEFORE_DECISION}),
    S.AWAITING_MERCHANT: frozenset({S.INVESTIGATING, S.DECISION_PENDING, *_BEFORE_DECISION}),
    S.AWAITING_NETWORK: frozenset({S.INVESTIGATING, S.DECISION_PENDING, *_BEFORE_DECISION}),
    S.AWAITING_CUSTOMER: frozenset({S.INVESTIGATING, S.DECISION_PENDING, *_BEFORE_DECISION}),
    S.DECISION_PENDING: frozenset(
        {S.APPROVED, S.DECLINED, S.INVESTIGATING, S.AWAITING_CUSTOMER, *_BEFORE_DECISION}
    ),
    S.APPROVED: frozenset({S.CLOSED}),
    S.DECLINED: frozenset({S.CLOSED, S.REOPENED}),
    S.CLOSED: frozenset({S.REOPENED}),
    S.REOPENED: frozenset({S.INVESTIGATING, S.DECISION_PENDING, *_BEFORE_DECISION}),
    S.WITHDRAWN: frozenset(),
}

# Decided states: the outcome is known, even if the case is not CLOSED yet.
DECIDED_STATES = frozenset({S.APPROVED, S.DECLINED, S.CLOSED, S.WITHDRAWN})


class InvalidTransitionError(ValueError):
    def __init__(self, src: DisputeState, dst: DisputeState) -> None:
        super().__init__(f"a case in {src} cannot move to {dst}")
        self.src, self.dst = src, dst


def can_transition(src: DisputeState, dst: DisputeState) -> bool:
    return dst in ALLOWED[src]


def move_case(
    session: Session,
    dispute: Dispute,
    to: DisputeState,
    *,
    actor_type: ActorType,
    actor_id: str,
    rationale: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Change the case's state, or raise InvalidTransitionError. Writes one audit event.

    The caller commits, so the state change and its audit event are saved together.
    """
    src = dispute.state
    if not can_transition(src, to):
        raise InvalidTransitionError(src, to)
    dispute.state = to
    record_event(
        session,
        case_id=dispute.case_id,
        actor_type=actor_type,
        actor_id=actor_id,
        action="STATE_CHANGED",
        inputs={"from": src.value, **(details or {})},
        outputs={"to": to.value},
        rationale=rationale,
    )
