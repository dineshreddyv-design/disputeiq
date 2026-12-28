"""Mock ledger credits: card-ledger and core banking refuse to post one key twice."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from services.api.db import get_session
from services.api.enums import InstrumentType
from services.api.models import Instrument, LedgerPosting, Transaction
from services.mocks.main import app


@pytest.fixture
def db(fresh_seeded_sessionmaker: sessionmaker) -> sessionmaker:
    return fresh_seeded_sessionmaker


@pytest.fixture
def client(db: sessionmaker) -> Iterator[TestClient]:
    def _session() -> Iterator[Session]:
        with db() as s:
            yield s

    app.dependency_overrides[get_session] = _session
    yield TestClient(app)
    app.dependency_overrides.pop(get_session, None)


def a_txn(db: sessionmaker, kind: InstrumentType) -> int:
    with db() as s:
        return s.scalar(
            select(Transaction.id).join(Instrument).where(Instrument.type == kind).limit(1)
        )


def body(txn: int, key: str = "DSP-2026-000001:INSTANT", amount: int = 9_900) -> dict:
    return {"idempotency_key": key, "case_id": "DSP-2026-000001", "transaction_id": txn,
            "amount_paise": amount}  # fmt: skip


def postings(db: sessionmaker) -> int:
    with db() as s:
        return s.scalar(select(func.count()).select_from(LedgerPosting))


@pytest.mark.parametrize(
    ("path", "kind", "prefix"),
    [("/cbs/credits", InstrumentType.UPI, "CB"),
     ("/card-ledger/credits", InstrumentType.CREDIT_CARD, "CL"),
     ("/card-ledger/credits", InstrumentType.DEBIT_CARD, "CL")],
)  # fmt: skip
def test_post_then_replay_returns_the_same_posting(client, db, path, kind, prefix) -> None:
    txn = a_txn(db, kind)
    first = client.post(path, json=body(txn))
    again = client.post(path, json=body(txn))
    assert (first.status_code, again.status_code) == (201, 200)
    assert first.json()["reference"].startswith(prefix)
    assert again.json()["reference"] == first.json()["reference"]
    assert (first.json()["replayed"], again.json()["replayed"]) == (False, True)
    assert postings(db) == 1


def test_same_key_for_a_different_amount_is_409(client, db) -> None:
    txn = a_txn(db, InstrumentType.UPI)
    client.post("/cbs/credits", json=body(txn))
    assert client.post("/cbs/credits", json=body(txn, amount=10_000)).status_code == 409
    assert postings(db) == 1


def test_wrong_ledger_for_the_instrument_is_422(client, db) -> None:
    upi = a_txn(db, InstrumentType.UPI)
    card = a_txn(db, InstrumentType.CREDIT_CARD)
    assert client.post("/card-ledger/credits", json=body(upi)).status_code == 422
    assert client.post("/cbs/credits", json=body(card)).status_code == 422
    assert postings(db) == 0


def test_unknown_transaction_is_404(client) -> None:
    assert client.post("/cbs/credits", json=body(999_999)).status_code == 404


@pytest.mark.parametrize("amount", [0, -1])
def test_non_positive_amount_is_422(client, db, amount: int) -> None:
    txn = a_txn(db, InstrumentType.UPI)
    assert client.post("/cbs/credits", json=body(txn, amount=amount)).status_code == 422
