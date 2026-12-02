"""Customer case API (Sprint 2 step 1): file, list, view, withdraw."""

import uuid
from collections.abc import Iterator
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from services.api.db import get_session
from services.api.main import app
from services.api.models import AuditEvent, Dispute, Merchant, Transaction
from services.api.transactions import get_today

TODAY = date(2026, 11, 6)
RAHUL = 1
SEEDED_CASE = "DSP-2026-001042"  # Airtel, open since 29 Oct


@pytest.fixture
def db(fresh_seeded_sessionmaker: sessionmaker) -> sessionmaker:
    return fresh_seeded_sessionmaker


@pytest.fixture
def client(db: sessionmaker) -> Iterator[TestClient]:
    def _session() -> Iterator[Session]:
        with db() as s:
            yield s

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_today] = lambda: TODAY
    yield TestClient(app)
    app.dependency_overrides.pop(get_session, None)
    app.dependency_overrides.pop(get_today, None)


def txn_id(db: sessionmaker, merchant: str, member_id: int = RAHUL) -> int:
    """Id of the member's newest transaction at this merchant."""
    from services.api.models import Instrument

    with db() as s:
        return s.scalars(
            select(Transaction.id)
            .join(Merchant)
            .join(Instrument)
            .where(Merchant.name == merchant, Instrument.member_id == member_id)
            .order_by(Transaction.txn_date.desc())
        ).first()


def file(client: TestClient, txn: int, member_id: int = RAHUL, **overrides: object):
    body = {
        "transaction_id": txn,
        "reason_code": "NOT_RECEIVED",
        "description": "Order never arrived and the restaurant did not respond.",
        "idempotency_key": uuid.uuid4().hex,
    } | overrides
    return client.post(f"/members/{member_id}/disputes", json=body)


# --- submit -------------------------------------------------------------------


def test_file_a_dispute(client: TestClient, db: sessionmaker) -> None:
    res = file(client, txn_id(db, "Swiggy"))
    assert res.status_code == 201, res.text
    case = res.json()
    assert case["case_id"] == "DSP-2026-001043"  # next after the seeded case
    assert case["state"] == "SUBMITTED"
    assert case["is_open"] and case["can_withdraw"]
    assert case["disputed_amount_paise"] == 48600
    assert case["transaction"]["merchant_name"] == "Swiggy"
    assert case["tat_due_date"] == "2026-12-06"  # NOT_RECEIVED: 30 days (tat.yaml)
    assert [e["state"] for e in case["timeline"]] == ["SUBMITTED"]


def test_failed_transaction_gets_t_plus_5(client: TestClient, db: sessionmaker) -> None:
    case = file(client, txn_id(db, "Swiggy"), reason_code="FAILED_TXN").json()
    assert case["tat_due_date"] == "2026-11-11"


def test_submit_writes_an_audit_event(client: TestClient, db: sessionmaker) -> None:
    case = file(client, txn_id(db, "Swiggy")).json()
    with db() as s:
        ev = s.scalar(select(AuditEvent).where(AuditEvent.case_id == case["case_id"]))
    assert ev.action == "CASE_SUBMITTED"
    assert (ev.actor_type, ev.actor_id) == ("MEMBER", "member:1")
    assert ev.outputs["tat_due_date"] == case["tat_due_date"]


def test_same_key_twice_creates_one_case(client: TestClient, db: sessionmaker) -> None:
    key = uuid.uuid4().hex
    first = file(client, txn_id(db, "Swiggy"), idempotency_key=key)
    again = file(client, txn_id(db, "Swiggy"), idempotency_key=key)
    assert (first.status_code, again.status_code) == (201, 200)
    assert first.json()["case_id"] == again.json()["case_id"]
    with db() as s:
        assert len(s.scalars(select(Dispute).where(Dispute.idempotency_key == key)).all()) == 1


def test_key_reused_for_another_transaction_is_refused(
    client: TestClient, db: sessionmaker
) -> None:
    key = uuid.uuid4().hex
    assert file(client, txn_id(db, "Swiggy"), idempotency_key=key).status_code == 201
    res = file(client, txn_id(db, "Uber"), idempotency_key=key)
    assert res.status_code == 409
    assert res.json()["code"] == "IDEMPOTENCY_KEY_REUSED"


def test_second_dispute_on_same_transaction_is_refused(
    client: TestClient, db: sessionmaker
) -> None:
    assert file(client, txn_id(db, "Swiggy")).status_code == 201
    res = file(client, txn_id(db, "Swiggy"))
    assert (res.status_code, res.json()["code"]) == (409, "NOT_ELIGIBLE_DISPUTE_OPEN")


@pytest.mark.parametrize(
    ("merchant", "code"),
    [("Myntra", "NOT_ELIGIBLE_REFUNDED"), ("Airtel", "NOT_ELIGIBLE_DISPUTE_OPEN")],
)
def test_ineligible_transactions_are_refused(
    client: TestClient, db: sessionmaker, merchant: str, code: str
) -> None:
    res = file(client, txn_id(db, merchant))
    assert (res.status_code, res.json()["code"]) == (409, code)


def test_too_old_is_refused(client: TestClient, db: sessionmaker) -> None:
    app.dependency_overrides[get_today] = lambda: date(2027, 6, 1)
    res = file(client, txn_id(db, "Swiggy"))
    assert (res.status_code, res.json()["code"]) == (409, "NOT_ELIGIBLE_TOO_OLD")


def test_cannot_dispute_someone_elses_transaction(client: TestClient, db: sessionmaker) -> None:
    res = file(client, txn_id(db, "Swiggy"), member_id=2)
    assert (res.status_code, res.json()["code"]) == (404, "TRANSACTION_NOT_FOUND")


def test_partial_amount(client: TestClient, db: sessionmaker) -> None:
    case = file(client, txn_id(db, "BigBasket"), disputed_amount_paise=100000).json()
    assert case["disputed_amount_paise"] == 100000


def test_amount_above_the_payment_is_refused(client: TestClient, db: sessionmaker) -> None:
    res = file(client, txn_id(db, "BigBasket"), disputed_amount_paise=234001)
    assert (res.status_code, res.json()["code"]) == (422, "INVALID_AMOUNT")


@pytest.mark.parametrize(
    "overrides",
    [
        {"description": "too short"},
        {"description": "x" * 1001},
        {"reason_code": "FRAUD"},
        {"idempotency_key": "bad key!"},
        {"disputed_amount_paise": 0},
    ],
)
def test_bad_input_is_rejected(client: TestClient, db: sessionmaker, overrides: dict) -> None:
    assert file(client, txn_id(db, "Swiggy"), **overrides).status_code == 422


def test_card_numbers_in_the_description_are_masked(client: TestClient, db: sessionmaker) -> None:
    case = file(
        client, txn_id(db, "Swiggy"), description="Charged on card 4111 1111 1111 8812, not mine"
    ).json()
    assert case["description"] == "Charged on card XXXX8812, not mine"
    with db() as s:
        ev = s.scalar(select(AuditEvent).where(AuditEvent.case_id == case["case_id"]))
    assert "4111" not in str(ev.inputs)


def test_transactions_list_shows_the_new_case(client: TestClient, db: sessionmaker) -> None:
    case = file(client, txn_id(db, "Swiggy")).json()
    items = client.get(f"/members/{RAHUL}/transactions", params={"q": "Swiggy"}).json()["items"]
    swiggy = next(i for i in items if i["id"] == case["transaction"]["id"])
    assert swiggy["dispute_eligibility"] == {
        "status": "DISPUTE_OPEN",
        "refunded_on": None,
        "case_id": case["case_id"],
    }


# --- list and view ------------------------------------------------------------


def test_list_newest_first(client: TestClient, db: sessionmaker) -> None:
    new = file(client, txn_id(db, "Swiggy")).json()
    items = client.get(f"/members/{RAHUL}/disputes").json()["items"]
    assert [i["case_id"] for i in items] == [new["case_id"], SEEDED_CASE]


def test_list_only_shows_own_cases(client: TestClient) -> None:
    assert client.get("/members/2/disputes").json()["items"] == []


def test_view_seeded_case(client: TestClient) -> None:
    res = client.get(f"/members/{RAHUL}/disputes/{SEEDED_CASE}")
    assert res.status_code == 200
    case = res.json()
    assert (case["state"], case["transaction"]["merchant_name"]) == ("INVESTIGATING", "Airtel")


def test_cannot_view_someone_elses_case(client: TestClient) -> None:
    res = client.get(f"/members/2/disputes/{SEEDED_CASE}")
    assert (res.status_code, res.json()["code"]) == (404, "CASE_NOT_FOUND")


# --- withdraw -----------------------------------------------------------------


def test_withdraw(client: TestClient, db: sessionmaker) -> None:
    case = file(client, txn_id(db, "Swiggy")).json()
    res = client.post(f"/members/{RAHUL}/disputes/{case['case_id']}/withdraw")
    assert res.status_code == 200
    body = res.json()
    assert (body["state"], body["is_open"], body["can_withdraw"]) == ("WITHDRAWN", False, False)
    assert [e["state"] for e in body["timeline"]] == ["SUBMITTED", "WITHDRAWN"]


def test_withdraw_twice_is_harmless(client: TestClient, db: sessionmaker) -> None:
    case = file(client, txn_id(db, "Swiggy")).json()
    url = f"/members/{RAHUL}/disputes/{case['case_id']}/withdraw"
    client.post(url)
    assert client.post(url).status_code == 200
    with db() as s:
        changes = s.scalars(
            select(AuditEvent).where(
                AuditEvent.case_id == case["case_id"], AuditEvent.action == "STATE_CHANGED"
            )
        ).all()
    assert len(changes) == 1


def test_after_withdraw_the_transaction_can_be_disputed_again(
    client: TestClient, db: sessionmaker
) -> None:
    case = file(client, txn_id(db, "Swiggy")).json()
    client.post(f"/members/{RAHUL}/disputes/{case['case_id']}/withdraw")
    assert file(client, txn_id(db, "Swiggy")).status_code == 201


def test_decided_case_cannot_be_withdrawn(client: TestClient, db: sessionmaker) -> None:
    with db() as s:
        s.scalar(select(Dispute).where(Dispute.case_id == SEEDED_CASE)).state = "APPROVED"
        s.commit()
    res = client.post(f"/members/{RAHUL}/disputes/{SEEDED_CASE}/withdraw")
    assert (res.status_code, res.json()["code"]) == (409, "CANNOT_WITHDRAW")
