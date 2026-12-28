"""Customer case API (Sprint 2 step 1): file, list, view, withdraw."""

import uuid
from collections.abc import Iterator
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from services.api.cases.state_machine import move_case
from services.api.db import get_session
from services.api.enums import ActorType, CreditStatus, DisputeState
from services.api.main import app
from services.api.models import AuditEvent, Credit, Dispute, Merchant, Transaction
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


# --- attachments (step 5) -----------------------------------------------------

PDF = b"%PDF-1.4\n% synthetic test receipt\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32


def b64(data: bytes) -> str:
    import base64

    return base64.b64encode(data).decode()


def form_rules():
    from services.rules.config_loader import dispute_form_config

    return dispute_form_config()


def test_file_with_attachments(client: TestClient, db: sessionmaker) -> None:
    res = file(
        client,
        txn_id(db, "Swiggy"),
        attachments=[
            {"filename": "receipt.pdf", "data_base64": b64(PDF)},
            {"filename": "C:\\Users\\me\\screen shot.png", "data_base64": b64(PNG)},
        ],
    )
    assert res.status_code == 201, res.text
    assert res.json()["attachments"] == [
        {"filename": "receipt.pdf", "content_type": "application/pdf", "size_bytes": len(PDF)},
        {"filename": "screen shot.png", "content_type": "image/png", "size_bytes": len(PNG)},
    ]
    with db() as s:
        ev = s.scalar(
            select(AuditEvent).where(
                AuditEvent.case_id == res.json()["case_id"], AuditEvent.action == "CASE_SUBMITTED"
            )
        )
    logged = ev.inputs["attachments"]
    assert [a["filename"] for a in logged] == ["receipt.pdf", "screen shot.png"]
    assert all(len(a["sha256"]) == 64 for a in logged)
    assert "data" not in str(logged)  # the audit log keeps facts about the file, not the file


def test_type_comes_from_the_bytes_not_the_name(client: TestClient, db: sessionmaker) -> None:
    res = file(
        client,
        txn_id(db, "Swiggy"),
        attachments=[{"filename": "photo.pdf", "data_base64": b64(JPEG)}],
    )
    assert res.json()["attachments"][0]["content_type"] == "image/jpeg"


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"MZ\x90\x00 not a document", "ATTACHMENT_TYPE_NOT_ALLOWED"),  # a Windows program
        (b"<html><script>alert(1)</script>", "ATTACHMENT_TYPE_NOT_ALLOWED"),
        (b"", "ATTACHMENT_EMPTY"),
    ],
)
def test_bad_files_are_refused(
    client: TestClient, db: sessionmaker, data: bytes, code: str
) -> None:
    body = {"filename": "receipt.pdf", "data_base64": b64(data) or "="}
    res = file(client, txn_id(db, "Swiggy"), attachments=[body])
    assert res.status_code == 422
    if data:
        assert res.json()["code"] == code


def test_unreadable_upload_is_refused(client: TestClient, db: sessionmaker) -> None:
    res = file(
        client, txn_id(db, "Swiggy"), attachments=[{"filename": "a.pdf", "data_base64": "@@@"}]
    )
    assert (res.status_code, res.json()["code"]) == (422, "ATTACHMENT_UNREADABLE")


def test_size_limit_from_config(client: TestClient, db: sessionmaker) -> None:
    limit = form_rules().attachments.max_bytes_per_file
    at_limit = PDF + b"0" * (limit - len(PDF))
    over = at_limit + b"0"
    res = file(
        client, txn_id(db, "Swiggy"), attachments=[{"filename": "b.pdf", "data_base64": b64(over)}]
    )
    assert (res.status_code, res.json()["code"]) == (422, "ATTACHMENT_TOO_LARGE")
    ok = file(
        client,
        txn_id(db, "Swiggy"),
        attachments=[{"filename": "b.pdf", "data_base64": b64(at_limit)}],
    )
    assert ok.status_code == 201, ok.text


def test_file_count_limit_from_config(client: TestClient, db: sessionmaker) -> None:
    n = form_rules().attachments.max_files
    one = {"filename": "r.pdf", "data_base64": b64(PDF)}
    res = file(client, txn_id(db, "Swiggy"), attachments=[one] * (n + 1))
    assert (res.status_code, res.json()["code"]) == (422, "TOO_MANY_ATTACHMENTS")
    assert file(client, txn_id(db, "Swiggy"), attachments=[one] * n).status_code == 201


def test_refused_file_creates_no_case(client: TestClient, db: sessionmaker) -> None:
    bad = {"filename": "x.pdf", "data_base64": b64(b"plain text")}
    file(client, txn_id(db, "Swiggy"), attachments=[bad])
    with db() as s:
        assert s.scalars(select(Dispute)).all()[-1].case_id == SEEDED_CASE


def test_card_numbers_in_a_filename_are_masked(client: TestClient, db: sessionmaker) -> None:
    res = file(
        client,
        txn_id(db, "Swiggy"),
        attachments=[{"filename": "statement 4111111111118812.pdf", "data_base64": b64(PDF)}],
    )
    assert "4111" not in res.json()["attachments"][0]["filename"]


def test_description_limits_from_config(client: TestClient, db: sessionmaker) -> None:
    rules = form_rules()
    short = "x" * (rules.description_min_chars - 1)
    long = "x" * (rules.description_max_chars + 1)
    for text in (short, long, "   " + short + "   "):
        res = file(client, txn_id(db, "Swiggy"), description=text)
        assert (res.status_code, res.json()["code"]) == (422, "INVALID_DESCRIPTION")
    exact = "x" * rules.description_min_chars
    assert file(client, txn_id(db, "Swiggy"), description=exact).status_code == 201


# --- form settings, single transaction, credits (step 5) ----------------------


def test_dispute_form_settings_match_config(client: TestClient) -> None:
    rules = form_rules()
    body = client.get("/dispute-form").json()
    assert body["reason_codes"] == [
        "FAILED_TXN",
        "CREDIT_NOT_PROCESSED",
        "NOT_RECEIVED",
        "DUPLICATE_OR_WRONG_AMOUNT",
        "RECURRING_AFTER_CANCEL",
    ]
    assert body["description_min_chars"] == rules.description_min_chars
    assert body["description_max_chars"] == rules.description_max_chars
    assert body["attachments"] == rules.attachments.model_dump()


def test_get_one_transaction(client: TestClient, db: sessionmaker) -> None:
    body = client.get(f"/members/{RAHUL}/transactions/{txn_id(db, 'Swiggy')}").json()
    assert body["merchant"]["name"] == "Swiggy"
    assert body["dispute_eligibility"]["status"] == "ELIGIBLE"
    airtel = client.get(f"/members/{RAHUL}/transactions/{txn_id(db, 'Airtel')}").json()
    assert airtel["dispute_eligibility"]["case_id"] == SEEDED_CASE


def test_cannot_get_someone_elses_transaction(client: TestClient, db: sessionmaker) -> None:
    assert client.get(f"/members/2/transactions/{txn_id(db, 'Swiggy')}").status_code == 404


def test_case_shows_its_credits(client: TestClient, db: sessionmaker) -> None:
    from datetime import UTC, datetime

    from services.api.enums import ActorType, CreditStatus, CreditType, Ledger
    from services.api.models import Credit

    case = file(client, txn_id(db, "Swiggy")).json()
    assert case["credits"] == []
    with db() as s:
        d = s.scalar(select(Dispute).where(Dispute.case_id == case["case_id"]))
        s.add(
            Credit(
                idempotency_key=f"{d.case_id}:INSTANT",
                dispute_id=d.id,
                credit_type=CreditType.INSTANT,
                amount_paise=48600,
                status=CreditStatus.POSTED,
                ledger=Ledger.CBS,
                ledger_reference="CBS-TEST",
                requested_by_type=ActorType.RULES,
                requested_by="rules",
                business_date=TODAY,
                posted_at=datetime(2026, 11, 6, 10, 0, tzinfo=UTC),
            )
        )
        s.commit()
    credits = client.get(f"/members/{RAHUL}/disputes/{case['case_id']}").json()["credits"]
    assert credits == [
        {
            "credit_type": "INSTANT",
            "amount_paise": 48600,
            "status": "POSTED",
            "posted_at": "2026-11-06T10:00:00Z",
        }
    ]


# --- review fixes: races and money ---------------------------------------------------


def test_database_refuses_two_active_disputes_on_one_payment(
    client: TestClient, db: sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two tabs file at once and both pass the 'already disputed?' check: the database's
    one-active-dispute rule refuses the second, with the normal message."""
    from services.api.cases import service as case_service

    txn = txn_id(db, "Swiggy")
    assert file(client, txn).status_code == 201
    monkeypatch.setattr(case_service, "_refuse_if_not_eligible", lambda *a: None)  # raced past
    res = file(client, txn)
    assert (res.status_code, res.json()["code"]) == (409, "NOT_ELIGIBLE_DISPUTE_OPEN")
    with db() as s:
        assert len(s.scalars(select(Dispute).where(Dispute.transaction_id == txn)).all()) == 1


def test_finished_cases_free_the_payment_for_a_new_dispute(db: sessionmaker) -> None:
    with db() as s:
        d = s.scalar(select(Dispute).where(Dispute.case_id == SEEDED_CASE))
        assert d.active_transaction_id == d.transaction_id
        move_case(s, d, DisputeState.WITHDRAWN, actor_type=ActorType.MEMBER, actor_id="member:1")
        s.commit()
        assert d.active_transaction_id is None


def test_two_cases_taking_the_same_number_both_get_filed(
    client: TestClient, db: sessionmaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two members submit together and compute the same next case number: the loser retries
    with the next number instead of failing with a 500."""
    from services.api.cases import service as case_service

    first = file(client, txn_id(db, "Swiggy")).json()["case_id"]
    real_next = case_service._next_case_id
    calls: list[str] = []

    def same_number_once(session: Session, year: int) -> str:
        calls.append("x")
        return first if len(calls) == 1 else real_next(session, year)

    monkeypatch.setattr(case_service, "_next_case_id", same_number_once)
    res = file(client, txn_id(db, "Zomato"))
    assert res.status_code == 201, res.text
    assert res.json()["case_id"] != first and len(calls) == 2


def test_cannot_withdraw_once_money_is_moving(client: TestClient, db: sessionmaker) -> None:
    """A credit has started on the case: withdrawing (then filing again) could pay twice."""
    case_id = file(client, txn_id(db, "Swiggy")).json()["case_id"]
    with db() as s:
        d = s.scalar(select(Dispute).where(Dispute.case_id == case_id))
        move_case(s, d, DisputeState.TRIAGED, actor_type=ActorType.RULES, actor_id="rules")
        s.add(Credit(idempotency_key=f"{case_id}:INSTANT", dispute_id=d.id, credit_type="INSTANT",
                     amount_paise=100, status=CreditStatus.PENDING, ledger="CBS",
                     requested_by_type=ActorType.RULES, requested_by="rules",
                     business_date=TODAY))  # fmt: skip
        s.commit()
    assert client.get(f"/members/{RAHUL}/disputes/{case_id}").json()["can_withdraw"] is False
    res = client.post(f"/members/{RAHUL}/disputes/{case_id}/withdraw")
    assert (res.status_code, res.json()["code"]) == (409, "CREDIT_IN_PROGRESS")
