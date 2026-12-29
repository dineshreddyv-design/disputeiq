"""Late-case compensation (Sprint 3 step 1): the rule, payments, the hourly job and the API.

Limits come from compensation.yaml, the same file production uses.
"""

import threading
from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from data.seed.demo_late_cases import LATE_ANALYST, LATE_AUTO, load_late_cases
from data.seed.load import load
from services.api.cases.compensation import unpaid_cases
from services.api.cases.state_machine import move_case
from services.api.enums import (
    ActorType,
    CreditStatus,
    CreditType,
    DisputeState,
    ReasonCode,
)
from services.api.models import (
    AuditEvent,
    AutoCreditBudgetDay,
    Credit,
    Dispute,
    LedgerPosting,
)
from services.payments.service import Outcome
from services.payments.service import request_credit as real_request
from services.rules.compensation import compensation_paise, late_days
from services.rules.config_loader import compensation_config, tier_config
from services.scheduler.tat_job import run_once
from tests.test_payments import (
    TODAY,
    Down,
    LostAnswer,
    approve,
    credited,
    db,  # noqa: F401 - fixtures
    ledger,  # noqa: F401
    open_case,
    pay,
)
from tests.test_workbench import (
    ASHA,
    KAVYA,
    Payments,
    as_,
    client,  # noqa: F401
    payments,  # noqa: F401
    payments_http,  # noqa: F401
)

# ruff: noqa: F811 - pytest fixtures imported above are used as arguments
CFG = compensation_config()
TAT = CreditType.TAT_COMPENSATION
S = DisputeState
MAX_DAYS = CFG.max_auto_per_case_paise // CFG.per_day_paise
DUE = date(2026, 10, 30)


# --- the rule -------------------------------------------------------------------


def test_config_values_agreed_with_the_product_owner() -> None:
    assert (CFG.per_day_inr, CFG.max_auto_per_case_inr, CFG.daily_budget_inr) == (100, 3000, 50000)
    assert CFG.reason_codes == [ReasonCode.FAILED_TXN]
    assert CFG.check_every_minutes == 60


@pytest.mark.parametrize(("offset", "days"), [(-3, 0), (0, 0), (1, 1), (30, 30), (31, 31)])
def test_late_days_and_amount(offset: int, days: int) -> None:
    resolved = DUE + timedelta(days=offset)
    assert late_days(DUE, resolved) == days
    assert compensation_paise(ReasonCode.FAILED_TXN, DUE, resolved, CFG) == days * 10_000


@pytest.mark.parametrize("reason", [r for r in ReasonCode if r is not ReasonCode.FAILED_TXN])
def test_other_reasons_get_nothing(reason: ReasonCode) -> None:
    assert compensation_paise(reason, DUE, DUE + timedelta(days=10), CFG) == 0


# --- helpers --------------------------------------------------------------------


def make_late(db: sessionmaker, case_id: str, days: int) -> None:
    with db() as s:
        d = s.scalars(select(Dispute).where(Dispute.case_id == case_id)).one()
        d.tat_due_date = TODAY - timedelta(days=days)
        s.commit()


def set_state(db: sessionmaker, case_id: str, state: DisputeState) -> None:
    with db() as s:
        d = s.scalars(select(Dispute).where(Dispute.case_id == case_id)).one()
        move_case(s, d, state, actor_type=ActorType.HUMAN, actor_id=ASHA)
        s.commit()


def late_approved(db, ledger, days: int, rupees: int = 200, **kw: Any) -> str:
    """A failed payment refunded today by an analyst, `days` after its resolve-by date."""
    case_id = open_case(db, rupees=rupees, tier=2, state=S.DECISION_PENDING, **kw)
    make_late(db, case_id, days)
    assert approve(db, ledger, case_id, rupees).outcome is Outcome.POSTED
    set_state(db, case_id, S.APPROVED)
    return case_id


def compensate(db, ledger, case_id: str, days: int, actor=ActorType.SYSTEM, by="tat-job", cfg=CFG):
    from services.payments.service import CreditRequest

    req = CreditRequest(case_id, TAT, days * CFG.per_day_paise, actor, by)
    with db() as s:
        return real_request(
            s, req, today=TODAY, config=tier_config(), ledger=ledger, compensation=cfg
        )


def comp_credits(db: sessionmaker, case_id: str) -> list[Credit]:
    with db() as s:
        return list(
            s.scalars(
                select(Credit).join(Dispute)
                .where(Dispute.case_id == case_id, Credit.credit_type == TAT)
            )
        )  # fmt: skip


def comp_postings(db: sessionmaker) -> int:
    with db() as s:
        return s.scalar(
            select(func.count(LedgerPosting.id)).where(
                LedgerPosting.idempotency_key.like("%:TAT_COMPENSATION")
            )
        )


def comp_budget_used(db: sessionmaker) -> int:
    with db() as s:
        row = s.get(AutoCreditBudgetDay, TODAY)
        return row.compensation_used_paise if row else 0


def event_count(db: sessionmaker, case_id: str, action: str) -> int:
    with db() as s:
        return s.scalar(
            select(func.count(AuditEvent.id)).where(
                AuditEvent.case_id == case_id, AuditEvent.action == action
            )
        )


# --- payments -------------------------------------------------------------------


def test_compensation_is_paid_on_top_of_the_refund(db, ledger) -> None:
    case_id = late_approved(db, ledger, days=3)
    assert compensate(db, ledger, case_id, 3).outcome is Outcome.POSTED
    [c] = comp_credits(db, case_id)
    assert (c.amount_paise, c.status, c.posted_on) == (30_000, CreditStatus.POSTED, TODAY)
    assert credited(db, case_id) == 200 * 100  # the refund, unchanged
    assert comp_budget_used(db) == 30_000
    with db() as s:  # the instant-credit budget is a separate total
        assert s.get(AutoCreditBudgetDay, TODAY).used_paise == 0


def test_compensation_does_not_use_up_the_refund_cap(db, ledger) -> None:
    """A later refund check on the same payment must not count compensation as refunded money."""
    from services.payments.service import _credited_or_pending

    case_id = late_approved(db, ledger, days=3)
    compensate(db, ledger, case_id, 3)
    with db() as s:
        d = s.scalars(select(Dispute).where(Dispute.case_id == case_id)).one()
        assert _credited_or_pending(s, d) == 200 * 100


def test_retry_and_lost_answer_pay_once(db, ledger) -> None:
    case_id = late_approved(db, ledger, days=2)
    assert compensate(db, LostAnswer(ledger), case_id, 2).outcome is Outcome.PENDING
    for _ in range(2):
        again = compensate(db, ledger, case_id, 2)
        assert again.outcome is Outcome.POSTED and again.replayed
    assert len(comp_credits(db, case_id)) == 1 and comp_postings(db) == 1
    assert comp_budget_used(db) == 20_000


def test_automatic_limit_is_30_days(db, ledger) -> None:
    at_limit = late_approved(db, ledger, days=MAX_DAYS)
    assert compensate(db, ledger, at_limit, MAX_DAYS).outcome is Outcome.POSTED
    over = late_approved(db, ledger, days=MAX_DAYS + 1)
    refused = compensate(db, ledger, over, MAX_DAYS + 1)
    assert refused.reasons == ("COMPENSATION_NEEDS_ANALYST",)
    assert comp_credits(db, over) == []
    human = compensate(db, ledger, over, MAX_DAYS + 1, ActorType.HUMAN, ASHA)
    assert human.outcome is Outcome.POSTED
    assert comp_budget_used(db) == CFG.max_auto_per_case_paise  # the analyst's is not automatic


@pytest.mark.parametrize("actor", [ActorType.AGENT, ActorType.MEMBER, ActorType.RULES])
def test_only_the_job_or_an_analyst_may_ask(db, ledger, actor) -> None:
    case_id = late_approved(db, ledger, days=1)
    assert "COMPENSATION_REQUESTER_NOT_ALLOWED" in compensate(
        db, ledger, case_id, 1, actor, "x"
    ).reasons  # fmt: skip


def test_the_caller_cannot_choose_the_amount(db, ledger) -> None:
    case_id = late_approved(db, ledger, days=1)
    assert compensate(db, ledger, case_id, 2).reasons == ("COMPENSATION_AMOUNT_MISMATCH",)
    assert comp_postings(db) == 0


def test_on_time_open_and_declined_cases_are_refused(db, ledger) -> None:
    on_time = late_approved(db, ledger, days=0)
    assert "COMPENSATION_NOT_DUE" in compensate(db, ledger, on_time, 1).reasons
    still_open = open_case(db, rupees=150, tier=2, state=S.DECISION_PENDING)
    make_late(db, still_open, 5)
    assert "CASE_STATE_DECISION_PENDING" in compensate(db, ledger, still_open, 5).reasons
    set_state(db, still_open, S.DECLINED)
    assert "CASE_STATE_DECLINED" in compensate(db, ledger, still_open, 5).reasons


@pytest.mark.parametrize(("left", "ok"), [(20_000, True), (19_999, False)])
def test_daily_budget_at_and_over_the_limit(db, ledger, left: int, ok: bool) -> None:
    case_id = late_approved(db, ledger, days=2)  # ₹200
    with db() as s:
        used = CFG.daily_budget_paise - left
        s.merge(AutoCreditBudgetDay(day=TODAY, used_paise=0, compensation_used_paise=used))
        s.commit()
    result = compensate(db, ledger, case_id, 2)
    if ok:
        assert result.outcome is Outcome.POSTED
        assert comp_budget_used(db) == CFG.daily_budget_paise
    else:
        assert result.reasons == ("COMPENSATION_DAILY_BUDGET_EXHAUSTED",)
        assert comp_credits(db, case_id) == [] and comp_postings(db) == 0


# --- the hourly job ---------------------------------------------------------------


def job(db, payments, automatic: bool = True, today: date = TODAY):
    return run_once(db, payments, today, CFG, automatic=automatic)


def test_job_marks_late_open_cases_once_and_pays_nothing(db, ledger, payments: Payments) -> None:
    case_id = open_case(db, rupees=150, tier=2, state=S.DECISION_PENDING)
    make_late(db, case_id, 0)
    assert job(db, payments).breached == []  # due today is not late
    make_late(db, case_id, 1)
    assert job(db, payments).breached == [case_id]
    assert job(db, payments).breached == []
    assert event_count(db, case_id, "TAT_BREACHED") == 1
    assert payments.calls == []


def test_job_pays_approved_late_cases_once(db, ledger, payments: Payments) -> None:
    case_id = late_approved(db, ledger, days=4)
    assert job(db, payments).paid == [case_id]
    assert job(db, payments).paid == []
    [c] = comp_credits(db, case_id)
    assert (c.amount_paise, c.requested_by) == (40_000, "tat-job")


def test_late_days_stop_when_the_refund_is_posted(db, ledger, payments: Payments) -> None:
    """The job running a week later still pays for the days until the refund, not until today."""
    case_id = late_approved(db, ledger, days=4)
    job(db, payments, today=TODAY + timedelta(days=7))
    assert comp_credits(db, case_id)[0].amount_paise == 40_000


def test_declined_and_withdrawn_cases_get_nothing(db, ledger, payments: Payments) -> None:
    for end in (S.DECLINED, S.WITHDRAWN):
        case_id = open_case(db, rupees=150, tier=2, state=S.DECISION_PENDING)
        make_late(db, case_id, 5)
        set_state(db, case_id, end)
    result = job(db, payments)
    assert (result.breached, result.paid, payments.calls) == ([], [], [])


def test_instant_credits_on_late_cases_count_too(db, ledger, payments: Payments) -> None:
    case_id = open_case(db)
    make_late(db, case_id, 2)
    assert pay(db, ledger, case_id).outcome is Outcome.POSTED
    set_state(db, case_id, S.APPROVED)
    assert job(db, payments).paid == [case_id]


def test_above_the_limit_is_flagged_once_not_paid(db, ledger, payments: Payments) -> None:
    case_id = late_approved(db, ledger, days=MAX_DAYS + 1)
    assert job(db, payments).flagged == [case_id]
    assert job(db, payments).flagged == []
    assert event_count(db, case_id, "COMPENSATION_NEEDS_APPROVAL") == 1
    assert payments.calls == [] and comp_credits(db, case_id) == []


def test_switch_off_leaves_compensation_to_an_analyst(db, ledger, payments: Payments) -> None:
    case_id = late_approved(db, ledger, days=1)
    assert job(db, payments, automatic=False).flagged == [case_id]
    assert payments.calls == []


def test_payments_down_or_ledger_down_is_finished_later(db, ledger, payments: Payments) -> None:
    case_id = late_approved(db, ledger, days=1)
    payments.mode = "down"
    assert job(db, payments).failed == [case_id]
    assert compensate(db, Down(), case_id, 1).outcome is Outcome.PENDING
    payments.mode = "real"
    assert job(db, payments).paid == [case_id]
    assert comp_postings(db) == 1


def test_two_jobs_at_once_pay_once(db, ledger, payments: Payments) -> None:
    case_id = late_approved(db, ledger, days=3)
    late_open = open_case(db, rupees=150, tier=2, state=S.DECISION_PENDING)
    make_late(db, late_open, 1)
    start = threading.Barrier(2)
    errors: list[Exception] = []

    def go() -> None:
        try:
            start.wait()
            job(db, payments)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=go) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    job(db, payments)  # finishes anything a busy database interrupted
    assert len(comp_credits(db, case_id)) == 1 and comp_postings(db) == 1
    assert event_count(db, late_open, "TAT_BREACHED") == 1
    assert comp_budget_used(db) == 30_000


def test_paid_once_per_payment_even_if_disputed_again(db, ledger, payments: Payments) -> None:
    first = late_approved(db, ledger, days=2)
    job(db, payments)
    with db() as s:
        a = s.scalars(select(Dispute).where(Dispute.case_id == first)).one()
        a.state = S.CLOSED
        s.flush()
        b = Dispute(
            case_id="DSP-2026-900000", transaction_id=a.transaction_id, member_id=a.member_id,
            reason_code=a.reason_code, tier=2, state=S.APPROVED, submitted_on=TODAY,
            tat_due_date=TODAY - timedelta(days=9), disputed_amount_paise=100,
        )  # fmt: skip
        s.add(b)
        s.flush()
        s.add(Credit(
            idempotency_key="DSP-2026-900000:DISPUTE_APPROVED", dispute_id=b.id,
            credit_type=CreditType.DISPUTE_APPROVED, amount_paise=100, status=CreditStatus.POSTED,
            ledger="CBS", requested_by_type=ActorType.HUMAN, requested_by=ASHA,
            business_date=TODAY, posted_on=TODAY,
        ))  # fmt: skip
        s.commit()
    assert job(db, payments).paid == []
    second = compensate(db, ledger, "DSP-2026-900000", 9)
    assert second.reasons == ("COMPENSATION_ALREADY_GIVEN",)


# --- demo cases and the screens' API ------------------------------------------------


@pytest.fixture
def late_demo(db: sessionmaker) -> sessionmaker:
    with db() as s:
        assert load_late_cases(s) == 2
    return db


def test_demo_cases_are_added_once_and_survive_reseeding(late_demo, payments: Payments) -> None:
    job(late_demo, payments)
    with late_demo() as s:
        load(s)
        assert load_late_cases(s) == 0
        assert unpaid_cases(s, CFG)[0].case_id == LATE_ANALYST.case_id
    assert [c.amount_paise for c in comp_credits(late_demo, LATE_AUTO.case_id)] == [60_000]


def test_customer_sees_compensation(late_demo, client: TestClient, payments: Payments) -> None:
    path = f"/members/2/disputes/{LATE_AUTO.case_id}"
    waiting = {"status": "ON_ITS_WAY", "late_days": 6, "amount_paise": 60_000}
    assert client.get(path).json()["compensation"] == waiting
    job(late_demo, payments)
    body = client.get(path).json()
    assert body["compensation"] == waiting | {"status": "PAID"}
    assert body["credited_amount_paise"] == LATE_AUTO.rupees * 100


def test_open_late_case_shows_what_is_building_up(db, client: TestClient) -> None:
    case_id = open_case(db, rupees=150, tier=2, state=S.DECISION_PENDING)
    assert client.get(f"/members/1/disputes/{case_id}").json()["compensation"] is None
    make_late(db, case_id, 2)
    body = client.get(f"/members/1/disputes/{case_id}").json()
    assert body["overdue"] is True
    assert body["compensation"] == {
        "status": "ACCRUING", "late_days": 2, "amount_paise": 20_000
    }  # fmt: skip


def test_analyst_approves_compensation_above_the_limit(
    late_demo, client: TestClient, payments: Payments
) -> None:
    case_id = LATE_ANALYST.case_id
    queue = client.get("/review/cases?compensation_waiting=true", headers=as_(ASHA)).json()
    assert [i["case_id"] for i in queue["items"]] == [case_id]
    ops = client.get("/ops/summary", headers=as_(KAVYA)).json()
    assert ops["compensation_to_approve"] == 1

    url = f"/review/cases/{case_id}/approve-compensation"
    assert client.post(url, headers=as_(KAVYA)).status_code == 403
    res = client.post(url, headers=as_(ASHA))
    assert res.status_code == 200, res.text
    comp = res.json()["case"]["compensation"]
    assert comp == {
        "status": "PAID", "late_days": 35, "amount_paise": 350_000, "can_approve": False
    }  # fmt: skip
    again = client.post(url, headers=as_(ASHA))
    assert (again.status_code, again.json()["code"]) == (409, "NO_COMPENSATION_TO_APPROVE")
    ops = client.get("/ops/summary", headers=as_(KAVYA)).json()
    assert (ops["compensation_to_approve"], ops["compensation_paid_today_paise"]) == (0, 350_000)
    assert ops["compensation_auto_used_today_paise"] == 0


def test_analyst_approval_when_payments_is_down(
    late_demo, client: TestClient, payments: Payments
) -> None:
    payments.mode = "down"
    res = client.post(
        f"/review/cases/{LATE_ANALYST.case_id}/approve-compensation", headers=as_(ASHA)
    )
    assert res.status_code == 503
    assert comp_credits(late_demo, LATE_ANALYST.case_id) == []
