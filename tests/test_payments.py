"""Payments (Sprint 2 step 3): request_credit against a real database and the mock ledgers.

The two promises under test (CLAUDE.md rules 1 and 2):
- a retry never credits twice (same request again, lost ledger answers, racing duplicates);
- a refused request posts nothing (no credit row, no ledger posting, no budget used).
"""

from collections.abc import Iterator
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from services.api.audit import record_event
from services.api.cases.service import SubmitRequest, submit_dispute
from services.api.cases.state_machine import move_case
from services.api.db import get_session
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
from services.api.models import (
    AuditEvent,
    AutoCreditBudgetDay,
    Credit,
    Dispute,
    Instrument,
    LedgerPosting,
    Transaction,
)
from services.mocks.main import app as mocks_app
from services.payments import service as payments_service
from services.payments.ledger_client import HttpLedgerClient, LedgerError, Posting
from services.payments.main import app as payments_app
from services.payments.main import get_ledger, get_today
from services.payments.service import CreditRequest, CreditResult, Outcome, request_credit
from services.rules.config_loader import (
    dispute_form_config,
    eligibility_config,
    tat_config,
    tier_config,
)
from services.rules.tiering import AgentOutcome, AgentRecommendation

TODAY = date(2026, 11, 6)
CFG = tier_config()
RUPEE = 100
RAHUL, PRIYA, ARJUN = 1, 2, 3  # Arjun's account is under 90 days old
APPROVE = AgentRecommendation(AgentOutcome.APPROVE, confidence=0.95, evidence_complete=True)


# --- fixtures and helpers -----------------------------------------------------


@pytest.fixture
def db(fresh_seeded_sessionmaker: sessionmaker) -> sessionmaker:
    return fresh_seeded_sessionmaker


@pytest.fixture
def ledger(db: sessionmaker) -> Iterator[HttpLedgerClient]:
    """The real mock ledger app, in-process, on the same database."""

    def _session() -> Iterator[Session]:
        with db() as s:
            yield s

    mocks_app.dependency_overrides[get_session] = _session
    with TestClient(mocks_app) as http:
        yield HttpLedgerClient(http)
    mocks_app.dependency_overrides.pop(get_session, None)


def open_case(
    db: sessionmaker,
    *,
    member: int = RAHUL,
    instrument: InstrumentType = InstrumentType.UPI,
    rupees: int = 99,
    tier: int = 0,
    state: DisputeState = DisputeState.TRIAGED,
    avoid_merchants: frozenset[int] = frozenset(),
) -> str:
    """File a dispute on an eligible transaction, then triage it to `tier` and `state`."""
    with db() as s:
        txn = _eligible_txn(s, member, instrument, rupees * RUPEE, avoid_merchants)
        result = submit_dispute(
            s,
            SubmitRequest(
                member_id=member,
                transaction_id=txn.id,
                reason_code=ReasonCode.FAILED_TXN,
                description="Money debited but the payment failed.",
                idempotency_key=f"test-{txn.id}",
                disputed_amount_paise=rupees * RUPEE,
            ),
            TODAY,
            eligibility_config(),
            tat_config(),
            dispute_form_config(),
        )
        dispute = result.dispute
        move_case(s, dispute, DisputeState.TRIAGED, actor_type=ActorType.RULES, actor_id="rules")
        dispute.tier = tier
        if state is not DisputeState.TRIAGED:
            move_case(s, dispute, state, actor_type=ActorType.RULES, actor_id="rules")
        s.commit()
        return dispute.case_id


def _eligible_txn(
    s: Session, member: int, kind: InstrumentType, min_paise: int, avoid: frozenset[int]
) -> Transaction:
    candidates = s.scalars(
        select(Transaction)
        .join(Instrument)
        .where(
            Instrument.member_id == member,
            Instrument.type == kind,
            Transaction.status == TxnStatus.SETTLED,
            Transaction.refund_status == RefundStatus.NONE,
            Transaction.txn_date >= TODAY - timedelta(days=25),
            Transaction.amount_paise >= min_paise,
            ~Transaction.disputes.any(),
        )
        .order_by(Transaction.id)
    )
    for txn in candidates:
        if txn.merchant_id not in avoid:
            return txn
    raise LookupError("no eligible seeded transaction for this test")


def merchant_of(db: sessionmaker, case_id: str) -> int:
    with db() as s:
        return s.scalar(
            select(Transaction.merchant_id).join(Dispute).where(Dispute.case_id == case_id)
        )


def pay(
    db: sessionmaker,
    ledger: object,
    case_id: str,
    *,
    credit_type: CreditType = CreditType.INSTANT,
    rupees: int = 99,
    actor: ActorType = ActorType.RULES,
    by: str = "rules",
    **extra: object,
) -> CreditResult:
    req = CreditRequest(
        case_id=case_id,
        credit_type=credit_type,
        amount_paise=rupees * RUPEE,
        requested_by_type=actor,
        requested_by=by,
        **extra,
    )
    with db() as s:
        return request_credit(s, req, today=TODAY, config=CFG, ledger=ledger)


def approve(db: sessionmaker, ledger: object, case_id: str, rupees: int, **extra: object):
    return pay(
        db, ledger, case_id, credit_type=CreditType.DISPUTE_APPROVED, rupees=rupees,
        actor=ActorType.HUMAN, by="analyst:a.rao", **extra,
    )  # fmt: skip


def agent_on_record(db: sessionmaker, case_id: str, rec: AgentRecommendation) -> None:
    """Write what the agent's pipeline writes: the classification, the bank-records check and,
    for an approval, the recommendation. Payments reads these, never the request body."""
    with db() as s:
        events = [
            (ActorType.AGENT, "CASE_CLASSIFIED", {"confidence": rec.confidence}),
            (ActorType.AGENT, "EVIDENCE_CHECKED", {"complete": rec.evidence_complete}),
        ]
        if rec.outcome is AgentOutcome.APPROVE:
            events.append((ActorType.AGENT, "AGENT_RECOMMENDED_APPROVE", {}))
        for actor, action, outputs in events:
            record_event(s, case_id=case_id, actor_type=actor, actor_id="agent:test",
                         action=action, outputs=outputs)  # fmt: skip
        s.commit()


def agent_approve(db: sessionmaker, ledger: object, case_id: str, rupees: int, rec=APPROVE):
    agent_on_record(db, case_id, rec)
    return pay(
        db, ledger, case_id, credit_type=CreditType.DISPUTE_APPROVED, rupees=rupees,
        actor=ActorType.AGENT, by="agent:resolver", recommendation=rec,
    )  # fmt: skip


def count(db: sessionmaker, model: type, *where: object) -> int:
    with db() as s:
        return s.scalar(select(func.count()).select_from(model).where(*where))


def credited(db: sessionmaker, case_id: str) -> int:
    with db() as s:
        return s.scalar(select(Dispute.credited_amount_paise).where(Dispute.case_id == case_id))


def budget_used(db: sessionmaker) -> int:
    with db() as s:
        return (
            s.scalar(select(AutoCreditBudgetDay.used_paise).where(AutoCreditBudgetDay.day == TODAY))
            or 0
        )


def actions(db: sessionmaker, case_id: str) -> list[str]:
    with db() as s:
        return list(
            s.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.case_id == case_id, AuditEvent.action.like("CREDIT_%"))
                .order_by(AuditEvent.id)
            )
        )


def assert_nothing_posted(db: sessionmaker, case_id: str) -> None:
    assert count(db, Credit) == 0
    assert count(db, LedgerPosting) == 0
    assert credited(db, case_id) == 0
    assert budget_used(db) == 0
    assert actions(db, case_id)[-1] == "CREDIT_REFUSED"


class LostAnswer:
    """The ledger posts, but its answer never reaches payments (timeout after posting)."""

    def __init__(self, real: HttpLedgerClient) -> None:
        self.real = real

    def post_credit(self, ledger: Ledger, **kw: object) -> Posting:
        self.real.post_credit(ledger, **kw)
        raise LedgerError("timed out waiting for the ledger")


class Down:
    """The ledger is unreachable: nothing is posted."""

    def post_credit(self, ledger: Ledger, **kw: object) -> Posting:
        raise LedgerError("ledger unreachable")


# --- posting ------------------------------------------------------------------


def test_instant_upi_credit_posts_to_core_banking(db, ledger) -> None:
    case = open_case(db)
    result = pay(db, ledger, case)

    assert result.outcome is Outcome.POSTED and not result.replayed
    assert result.idempotency_key == f"{case}:INSTANT"
    assert result.ledger_reference.startswith("CB")
    with db() as s:
        credit = s.scalar(select(Credit))
        posting = s.scalar(select(LedgerPosting))
    assert credit.status is CreditStatus.POSTED and credit.ledger is Ledger.CBS
    assert posting.ledger is Ledger.CBS and posting.amount_paise == 99 * RUPEE
    assert posting.reference == credit.ledger_reference
    assert credited(db, case) == 99 * RUPEE
    assert budget_used(db) == 99 * RUPEE
    assert actions(db, case) == ["CREDIT_REQUESTED", "CREDIT_POSTED"]


def test_card_credit_posts_to_the_card_ledger(db, ledger) -> None:
    case = open_case(db, instrument=InstrumentType.CREDIT_CARD, rupees=2_000, tier=2,
                     state=DisputeState.DECISION_PENDING)  # fmt: skip
    result = approve(db, ledger, case, 2_000)
    assert result.outcome is Outcome.POSTED and result.ledger_reference.startswith("CL")
    with db() as s:
        assert s.scalar(select(LedgerPosting.ledger)) is Ledger.CARD


def test_audit_events_record_who_asked_and_what_happened(db, ledger) -> None:
    case = open_case(db)
    pay(db, ledger, case)
    with db() as s:
        events = s.scalars(
            select(AuditEvent).where(AuditEvent.case_id == case, AuditEvent.action.like("CREDIT_%"))
            .order_by(AuditEvent.id)
        ).all()  # fmt: skip
    requested, posted = events
    assert (requested.actor_type, requested.actor_id) == (ActorType.RULES, "rules")
    assert requested.inputs["amount_paise"] == 99 * RUPEE
    assert (posted.actor_type, posted.actor_id) == (ActorType.SYSTEM, "payments")
    assert posted.outputs["ledger_reference"].startswith("CB")


# --- a retry never credits twice ----------------------------------------------


def test_same_request_twice_credits_once(db, ledger) -> None:
    case = open_case(db)
    first = pay(db, ledger, case)
    second = pay(db, ledger, case)

    assert second.outcome is Outcome.POSTED and second.replayed
    assert second.ledger_reference == first.ledger_reference
    assert count(db, Credit) == 1 and count(db, LedgerPosting) == 1
    assert credited(db, case) == 99 * RUPEE
    assert budget_used(db) == 99 * RUPEE
    assert actions(db, case)[-1] == "CREDIT_REQUEST_REPEATED"


def test_lost_ledger_answer_then_retry_credits_once(db, ledger) -> None:
    case = open_case(db)
    first = pay(db, LostAnswer(ledger), case)
    assert first.outcome is Outcome.PENDING and first.reasons == ("LEDGER_UNAVAILABLE",)
    assert count(db, LedgerPosting) == 1  # the ledger did post
    assert credited(db, case) == 0  # but payments has not confirmed it

    retry = pay(db, ledger, case)
    assert retry.outcome is Outcome.POSTED and retry.replayed
    assert count(db, Credit) == 1 and count(db, LedgerPosting) == 1
    assert credited(db, case) == 99 * RUPEE
    assert budget_used(db) == 99 * RUPEE
    with db() as s:
        posted = s.scalar(select(AuditEvent).where(AuditEvent.action == "CREDIT_POSTED"))
    assert posted.outputs["ledger_replayed"] is True


def test_ledger_down_then_retry_posts_once(db, ledger) -> None:
    case = open_case(db)
    assert pay(db, Down(), case).outcome is Outcome.PENDING
    assert count(db, LedgerPosting) == 0
    assert "CREDIT_POST_FAILED" in actions(db, case)

    assert pay(db, ledger, case).outcome is Outcome.POSTED
    assert count(db, LedgerPosting) == 1 and credited(db, case) == 99 * RUPEE


def test_racing_duplicate_requests_credit_once(db, ledger, monkeypatch) -> None:
    """An identical request finishes while this one waits for the member's lock."""
    case = open_case(db)
    real_lock = payments_service.lock_member
    raced = []

    def competitor_first(session, member_id):
        if not raced:
            raced.append(None)  # set first: the duplicate takes this path too
            raced[0] = pay(db, ledger, case)
        real_lock(session, member_id)

    monkeypatch.setattr(payments_service, "lock_member", competitor_first)
    result = pay(db, ledger, case)

    assert raced[0].outcome is Outcome.POSTED
    assert result.outcome is Outcome.POSTED and result.replayed
    assert count(db, Credit) == 1 and count(db, LedgerPosting) == 1
    assert credited(db, case) == 99 * RUPEE and budget_used(db) == 99 * RUPEE


def test_two_instant_credits_at_once_respect_the_30_day_limit(db, ledger, monkeypatch) -> None:
    """Priya has one instant credit. Two more race: the second waits for the member lock, then
    counts the first, so the 30-day limit (2) holds."""
    used: set[int] = set()
    first = open_case(db, member=PRIYA)
    used.add(merchant_of(db, first))
    assert pay(db, ledger, first).outcome is Outcome.POSTED
    a = open_case(db, member=PRIYA, avoid_merchants=frozenset(used))
    used.add(merchant_of(db, a))
    b = open_case(db, member=PRIYA, avoid_merchants=frozenset(used))
    real_lock = payments_service.lock_member
    raced = []

    def other_case_first(session, member_id):
        if not raced:
            raced.append(None)
            raced[0] = pay(db, ledger, a)
        real_lock(session, member_id)

    monkeypatch.setattr(payments_service, "lock_member", other_case_first)
    result = pay(db, ledger, b)
    assert raced[0].outcome is Outcome.POSTED
    assert result.outcome is Outcome.REFUSED
    assert result.reasons == ("TIER0_TOO_MANY_AUTO_CREDITS_30D",)
    assert count(db, LedgerPosting) == 2


def test_same_key_with_a_different_amount_is_refused(db, ledger) -> None:
    case = open_case(db, rupees=2_000, tier=2, state=DisputeState.DECISION_PENDING)
    approve(db, ledger, case, 1_000)
    result = approve(db, ledger, case, 1_500)
    assert result.outcome is Outcome.REFUSED and result.reasons == ("IDEMPOTENCY_KEY_REUSED",)
    assert count(db, LedgerPosting) == 1 and credited(db, case) == 1_000 * RUPEE


# --- a refused request posts nothing ------------------------------------------


def test_new_account_instant_credit_refused(db, ledger) -> None:
    case = open_case(db, member=ARJUN)
    result = pay(db, ledger, case)
    assert result.outcome is Outcome.REFUSED
    assert "TIER0_ACCOUNT_TOO_NEW" in result.reasons
    assert_nothing_posted(db, case)


def test_refusal_does_not_block_a_later_valid_credit(db, ledger) -> None:
    case = open_case(db, member=ARJUN, tier=0)
    assert pay(db, ledger, case).outcome is Outcome.REFUSED
    with db() as s:
        d = s.scalar(select(Dispute).where(Dispute.case_id == case))
        d.tier = 2
        move_case(s, d, DisputeState.DECISION_PENDING, actor_type=ActorType.RULES, actor_id="rules")
        s.commit()
    assert approve(db, ledger, case, 99).outcome is Outcome.POSTED


def test_withdrawn_case_is_refused(db, ledger) -> None:
    case = open_case(db, rupees=2_000, tier=2, state=DisputeState.WITHDRAWN)
    result = approve(db, ledger, case, 2_000)
    assert result.reasons == ("CASE_STATE_WITHDRAWN",)
    assert_nothing_posted(db, case)


def test_unknown_case_is_refused_and_audited(db, ledger) -> None:
    result = pay(db, ledger, "DSP-2026-999999")
    assert result.outcome is Outcome.REFUSED and result.reasons == ("CASE_NOT_FOUND",)
    assert actions(db, "DSP-2026-999999") == ["CREDIT_REQUESTED", "CREDIT_REFUSED"]
    assert count(db, LedgerPosting) == 0


def test_more_than_the_disputed_amount_is_refused(db, ledger) -> None:
    case = open_case(db, rupees=2_000, tier=2, state=DisputeState.DECISION_PENDING)
    result = approve(db, ledger, case, 2_001)
    assert result.reasons == ("CREDIT_EXCEEDS_DISPUTED_AMOUNT",)
    assert_nothing_posted(db, case)


def test_agent_cannot_credit_on_a_decline(db, ledger) -> None:
    case = open_case(db, rupees=2_000, tier=1, state=DisputeState.DECISION_PENDING)
    decline = AgentRecommendation(AgentOutcome.DECLINE, 0.99, True)
    result = agent_approve(db, ledger, case, 2_000, rec=decline)
    assert "AGENT_RECOMMENDS_DECLINE" in result.reasons
    assert_nothing_posted(db, case)


def test_agent_confidence_just_below_threshold_is_refused(db, ledger) -> None:
    case = open_case(db, rupees=2_000, tier=1, state=DisputeState.DECISION_PENDING)
    low = AgentRecommendation(AgentOutcome.APPROVE, 0.8999, True)
    assert "CONFIDENCE_BELOW_THRESHOLD" in agent_approve(db, ledger, case, 2_000, rec=low).reasons
    assert_nothing_posted(db, case)


def test_agent_confidence_in_the_request_is_ignored(db, ledger) -> None:
    """Review fix: the audit log says 0.5 (or the member's text talked the model up and the bank
    records don't back it). A caller claiming 0.99 in the request changes nothing."""
    case = open_case(db, rupees=2_000, tier=1, state=DisputeState.DECISION_PENDING)
    agent_on_record(db, case, AgentRecommendation(AgentOutcome.APPROVE, 0.5, True))
    claimed = AgentRecommendation(AgentOutcome.APPROVE, 0.99, True)
    result = pay(db, ledger, case, credit_type=CreditType.DISPUTE_APPROVED, rupees=2_000,
                 actor=ActorType.AGENT, by="agent:resolver", recommendation=claimed)  # fmt: skip
    assert "CONFIDENCE_BELOW_THRESHOLD" in result.reasons
    assert_nothing_posted(db, case)


def test_model_confidence_cannot_replace_bank_records(db, ledger) -> None:
    """Review fix: the model says 1.0, the bank records don't back the member: confidence is 0."""
    case = open_case(db, rupees=2_000, tier=1, state=DisputeState.DECISION_PENDING)
    result = agent_approve(db, ledger, case, 2_000,
                           rec=AgentRecommendation(AgentOutcome.APPROVE, 1.0, False))  # fmt: skip
    assert {"CONFIDENCE_BELOW_THRESHOLD", "EVIDENCE_INCOMPLETE"} <= set(result.reasons)
    assert_nothing_posted(db, case)


def test_refiling_after_withdrawal_cannot_pay_the_same_payment_twice(db, ledger) -> None:
    """Review fix: credits are capped per payment, across every dispute about it."""
    case = open_case(db)
    assert pay(db, ledger, case).outcome is Outcome.POSTED
    with db() as s:  # the old race: withdrawn after the credit started
        d = s.scalar(select(Dispute).where(Dispute.case_id == case))
        txn = d.transaction_id
        move_case(s, d, DisputeState.WITHDRAWN, actor_type=ActorType.MEMBER, actor_id="member:1")
        again = Dispute(case_id="DSP-2026-099999", transaction_id=txn, member_id=d.member_id,
                        reason_code=ReasonCode.FAILED_TXN, state=DisputeState.DECISION_PENDING,
                        tier=2, tat_due_date=TODAY, submitted_on=TODAY,
                        disputed_amount_paise=d.disputed_amount_paise)  # fmt: skip
        s.add(again)
        s.commit()
    result = approve(db, ledger, "DSP-2026-099999", 99)
    assert result.reasons == ("CREDIT_EXCEEDS_DISPUTED_AMOUNT",)
    assert count(db, LedgerPosting) == 1


def test_agent_within_limits_posts(db, ledger) -> None:
    case = open_case(db, rupees=2_000, tier=1, state=DisputeState.DECISION_PENDING)
    assert agent_approve(db, ledger, case, 2_000).outcome is Outcome.POSTED


def test_tier3_needs_two_different_analysts(db, ledger) -> None:
    case = open_case(db, rupees=2_000, tier=3, state=DisputeState.DECISION_PENDING)
    alone = approve(db, ledger, case, 2_000)
    same_twice = approve(db, ledger, case, 2_000, approvers=("analyst:a.rao",))
    assert alone.reasons == same_twice.reasons == ("SECOND_APPROVER_REQUIRED",)
    assert_nothing_posted(db, case)

    both = approve(db, ledger, case, 2_000, approvers=("analyst:k.iyer",))
    assert both.outcome is Outcome.POSTED


# --- velocity and the daily budget, read from the credits table ---------------


def test_third_instant_credit_in_30_days_is_refused(db, ledger) -> None:
    # Priya: no earlier disputes, so two new ones do not make her a repeat disputer.
    used: set[int] = set()
    for _ in range(2):
        case = open_case(db, member=PRIYA, avoid_merchants=frozenset(used))
        used.add(merchant_of(db, case))
        assert pay(db, ledger, case).outcome is Outcome.POSTED
    third = open_case(db, member=PRIYA, avoid_merchants=frozenset(used))
    result = pay(db, ledger, third)
    assert result.reasons == ("TIER0_TOO_MANY_AUTO_CREDITS_30D",)
    assert count(db, LedgerPosting) == 2


def test_repeat_disputer_cannot_get_an_instant_credit(db, ledger) -> None:
    # Rahul already has one seeded dispute; two more make three earlier ones for the next.
    used: set[int] = set()
    for _ in range(2):
        case = open_case(db, avoid_merchants=frozenset(used))
        used.add(merchant_of(db, case))
        assert pay(db, ledger, case).outcome is Outcome.POSTED
    third = open_case(db, avoid_merchants=frozenset(used))
    assert pay(db, ledger, third).reasons == ("REPEAT_DISPUTER",)


def test_daily_budget_exhausted_is_refused(db, ledger) -> None:
    case = open_case(db)
    with db() as s:
        s.add(AutoCreditBudgetDay(day=TODAY, used_paise=CFG.tier0.daily_budget_paise - 98 * RUPEE))
        s.commit()
    result = pay(db, ledger, case)
    assert "TIER0_DAILY_BUDGET_EXHAUSTED" in result.reasons
    assert count(db, Credit) == 0 and count(db, LedgerPosting) == 0


def test_budget_taken_by_someone_else_after_the_checks_is_refused(db, ledger, monkeypatch) -> None:
    """Checks saw room in the budget, but another member's credit used it up before this one
    saved (the member lock does not cover other members: the budget UPDATE itself must refuse)."""
    case = open_case(db)
    limit = CFG.tier0.daily_budget_paise
    real_take = payments_service._take_budget

    def spent_elsewhere_then_take(session, credit_type, day, amount, limit_):
        # On SQLite another connection can't write while we hold the lock, so the other
        # member's spend is written through this connection, after our checks ran.
        session.execute(
            update(AutoCreditBudgetDay)
            .where(AutoCreditBudgetDay.day == day)
            .values(used_paise=limit)
        )
        return real_take(session, credit_type, day, amount, limit_)

    monkeypatch.setattr(payments_service, "_take_budget", spent_elsewhere_then_take)
    result = pay(db, ledger, case)
    assert result.outcome is Outcome.REFUSED
    assert result.reasons == ("TIER0_DAILY_BUDGET_EXHAUSTED",)
    assert count(db, Credit) == 0 and count(db, LedgerPosting) == 0
    assert budget_used(db) == 0  # the whole attempt rolled back, the budget untouched


# --- HTTP ---------------------------------------------------------------------


@pytest.fixture
def payments_client(db, ledger) -> Iterator[TestClient]:
    def _session() -> Iterator[Session]:
        with db() as s:
            yield s

    payments_app.dependency_overrides[get_session] = _session
    payments_app.dependency_overrides[get_today] = lambda: TODAY
    payments_app.dependency_overrides[get_ledger] = lambda: ledger
    yield TestClient(payments_app)
    payments_app.dependency_overrides.clear()


def test_http_credit_posts_and_replays(db, payments_client) -> None:
    case = open_case(db)
    body = {
        "case_id": case,
        "credit_type": "INSTANT",
        "amount_paise": 99 * RUPEE,
        "requested_by_type": "RULES",
        "requested_by": "rules",
    }
    first = payments_client.post("/credits", json=body)
    again = payments_client.post("/credits", json=body)
    assert first.status_code == again.status_code == 200
    assert first.json()["outcome"] == "POSTED" and not first.json()["replayed"]
    assert again.json()["replayed"] and count(db, LedgerPosting) == 1


def test_http_agent_recommendation_is_checked(db, payments_client) -> None:
    case = open_case(db, rupees=2_000, tier=1, state=DisputeState.DECISION_PENDING)
    resp = payments_client.post("/credits", json={
        "case_id": case, "credit_type": "DISPUTE_APPROVED", "amount_paise": 2_000 * RUPEE,
        "requested_by_type": "AGENT", "requested_by": "agent:resolver",
        "recommendation": {"outcome": "APPROVE", "confidence": 0.5, "evidence_complete": True},
    })  # fmt: skip
    assert resp.status_code == 200
    assert resp.json()["outcome"] == "REFUSED"
    assert "CONFIDENCE_BELOW_THRESHOLD" in resp.json()["reasons"]


@pytest.mark.parametrize(
    "bad",
    [{"amount_paise": 0}, {"amount_paise": -100}, {"credit_type": "BONUS"},
     {"requested_by_type": "ROBOT"}, {"requested_by": ""}],
)  # fmt: skip
def test_http_bad_input_is_422(payments_client, bad: dict) -> None:
    body = {
        "case_id": "DSP-2026-000001",
        "credit_type": "INSTANT",
        "amount_paise": 9_900,
        "requested_by_type": "RULES",
        "requested_by": "rules",
    } | bad
    assert payments_client.post("/credits", json=body).status_code == 422


def test_payments_health() -> None:
    assert TestClient(payments_app).get("/health").json() == {"status": "ok", "service": "payments"}


# --- sensitive mentions (classify_v2): the second check -------------------------


def mention_on_record(db: sessionmaker, case_id: str, mention: str) -> None:
    with db() as s:
        record_event(s, case_id=case_id, actor_type=ActorType.AGENT, actor_id="agent:test",
                     action="CASE_CLASSIFIED",
                     outputs={"confidence": 0.95, "mentions": [mention]})  # fmt: skip
        s.commit()


MENTIONS = ["COMPLAINT", "VULNERABILITY", "LEGAL_OR_MEDIA", "OMBUDSMAN"]


@pytest.mark.parametrize("mention", MENTIONS)
def test_instant_credit_refused_when_a_mention_is_on_record(db, ledger, mention) -> None:
    """Even if the case was wrongly left in Tier 0, payments reads the audit log and refuses."""
    case_id = open_case(db)
    mention_on_record(db, case_id, mention)
    result = pay(db, ledger, case_id)
    assert result.outcome is Outcome.REFUSED and mention in result.reasons
    assert count(db, LedgerPosting) == 0


@pytest.mark.parametrize("mention", MENTIONS)
def test_agent_credit_refused_when_a_mention_is_on_record(db, ledger, mention) -> None:
    case_id = open_case(db, rupees=400, tier=1, state=DisputeState.DECISION_PENDING)
    agent_on_record(db, case_id, APPROVE)
    mention_on_record(db, case_id, mention)
    result = pay(db, ledger, case_id, credit_type=CreditType.DISPUTE_APPROVED, rupees=400,
                 actor=ActorType.AGENT, by="agent:resolver", recommendation=APPROVE)  # fmt: skip
    assert result.outcome is Outcome.REFUSED and mention in result.reasons
    assert count(db, LedgerPosting) == 0


def test_an_analyst_can_still_approve_a_case_with_a_complaint(db, ledger) -> None:
    case_id = open_case(db, rupees=400, tier=2, state=DisputeState.DECISION_PENDING)
    mention_on_record(db, case_id, "COMPLAINT")
    assert approve(db, ledger, case_id, 400).outcome is Outcome.POSTED
