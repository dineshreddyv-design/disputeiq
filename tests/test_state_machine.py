"""Case state machine: every allowed move, refused moves, and the audit event each move writes."""

from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from services.api.cases.state_machine import (
    ALLOWED,
    InvalidTransitionError,
    can_transition,
    move_case,
)
from services.api.enums import ActorType, DisputeState
from services.api.models import AuditEvent, Dispute

S = DisputeState

ALLOWED_PAIRS = [(src, dst) for src, dsts in ALLOWED.items() for dst in sorted(dsts)]
REFUSED_PAIRS = [
    (src, dst) for src in DisputeState for dst in DisputeState if dst not in ALLOWED[src]
]


def test_every_state_has_rules() -> None:
    assert set(ALLOWED) == set(DisputeState)


@pytest.mark.parametrize(("src", "dst"), ALLOWED_PAIRS)
def test_allowed(src: DisputeState, dst: DisputeState) -> None:
    assert can_transition(src, dst)


@pytest.mark.parametrize(("src", "dst"), REFUSED_PAIRS)
def test_refused(src: DisputeState, dst: DisputeState) -> None:
    assert not can_transition(src, dst)


@pytest.mark.parametrize(
    ("src", "dst"),
    [
        (S.SUBMITTED, S.APPROVED),  # no decision without triage
        (S.SUBMITTED, S.DECLINED),
        (S.INVESTIGATING, S.APPROVED),  # decisions go through DECISION_PENDING
        (S.INVESTIGATING, S.DECLINED),
        (S.TRIAGED, S.DECLINED),  # agents never decline; only humans, from DECISION_PENDING
        (S.APPROVED, S.WITHDRAWN),  # can't withdraw after a decision
        (S.CLOSED, S.WITHDRAWN),
        (S.WITHDRAWN, S.REOPENED),  # withdrawn is final
    ],
)
def test_key_refusals(src: DisputeState, dst: DisputeState) -> None:
    assert not can_transition(src, dst)


def test_withdrawn_is_terminal() -> None:
    assert ALLOWED[S.WITHDRAWN] == frozenset()


def test_member_can_withdraw_any_open_case() -> None:
    open_states = [S.SUBMITTED, S.TRIAGED, S.INVESTIGATING, S.DECISION_PENDING, S.REOPENED]
    open_states += [S.AWAITING_MERCHANT, S.AWAITING_NETWORK, S.AWAITING_CUSTOMER]
    assert all(can_transition(s, S.WITHDRAWN) for s in open_states)


def _case(seeded_session: Session) -> Dispute:
    d = Dispute(
        case_id="DSP-2026-900001",
        transaction_id=1,
        member_id=1,
        reason_code="FAILED_TXN",
        state=S.SUBMITTED,
        tat_due_date=date(2026, 12, 1),
        submitted_on=date(2026, 11, 26),
        disputed_amount_paise=100,
    )
    seeded_session.add(d)
    return d


def test_move_case_changes_state_and_writes_audit(fresh_seeded_sessionmaker) -> None:
    with fresh_seeded_sessionmaker() as s:
        d = _case(s)
        move_case(s, d, S.TRIAGED, actor_type=ActorType.RULES, actor_id="rules", rationale="ok")
        s.commit()
        assert d.state is S.TRIAGED
        ev = s.scalar(select(AuditEvent).where(AuditEvent.case_id == d.case_id))
        assert ev is not None
        assert (ev.action, ev.inputs["from"], ev.outputs["to"]) == (
            "STATE_CHANGED",
            "SUBMITTED",
            "TRIAGED",
        )


def test_refused_move_changes_nothing(fresh_seeded_sessionmaker) -> None:
    with fresh_seeded_sessionmaker() as s:
        d = _case(s)
        with pytest.raises(InvalidTransitionError):
            move_case(s, d, S.APPROVED, actor_type=ActorType.AGENT, actor_id="agent")
        assert d.state is S.SUBMITTED
        s.flush()
        assert s.scalar(select(AuditEvent).where(AuditEvent.case_id == d.case_id)) is None
