"""Mock bank systems: card-ledger and cbs (Sprint 1 step 4)."""

from collections.abc import Callable, Iterator
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.api.db import get_session
from services.mocks.main import app

IST_OFFSET = timedelta(hours=5, minutes=30)


@pytest.fixture
def client(client_for: Callable[[FastAPI], TestClient]) -> Iterator[TestClient]:
    yield client_for(app)
    app.dependency_overrides.pop(get_session, None)


def _get(client: TestClient, system: str, member_id: int) -> dict:
    res = client.get(f"/{system}/transactions", params={"member_id": member_id})
    assert res.status_code == 200, res.text
    return res.json()


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value)


# --- card ledger ------------------------------------------------------------


def test_card_ledger_returns_only_cards_newest_first(client: TestClient) -> None:
    body = _get(client, "card-ledger", 1)
    txns = body["transactions"]
    assert body["system"] == "card-ledger" and body["count"] == len(txns) > 0
    assert {t["card"]["product"] for t in txns} == {"CREDIT", "DEBIT"}
    assert {t["card"]["masked_pan"] for t in txns} == {"••8812", "••4417"}
    keys = [(t["authorized_at"][:10], t["txn_id"]) for t in txns]
    assert keys == sorted(keys, reverse=True)


def test_card_ledger_mockup_rows(client: TestClient) -> None:
    txns = {t["merchant"]["name"]: t for t in _get(client, "card-ledger", 1)["transactions"][:3]}
    bigbasket, myntra, amazon = txns["BigBasket"], txns["Myntra"], txns["Amazon.in"]
    assert bigbasket["amount"] == {"value_paise": 234000, "currency": "INR"}
    assert bigbasket["card"] == {"masked_pan": "••8812", "network": "VISA", "product": "CREDIT"}
    assert myntra["refund"] == {"status": "FULL", "refunded_on": "2026-11-04"}
    assert amazon["refund"] == {"status": "PENDING", "refunded_on": None}
    assert amazon["card"]["product"] == "DEBIT"


def test_card_timestamps_follow_auth_clear_settle(client: TestClient) -> None:
    for member_id in (1, 2, 3):
        for t in _get(client, "card-ledger", member_id)["transactions"]:
            auth = _dt(t["authorized_at"])
            assert auth.utcoffset() == IST_OFFSET
            assert 8 <= auth.hour < 22
            assert len(t["rrn"]) == 12 and t["rrn"].isdigit()
            assert len(t["auth_code"]) == 6
            if t["status"] == "AUTHORIZED":
                assert t["cleared_at"] is None and t["settled_at"] is None
            else:
                assert auth < _dt(t["cleared_at"]) < _dt(t["settled_at"])


def test_card_ledger_never_returns_unmasked_numbers(client: TestClient) -> None:
    for member_id in (1, 2, 3):
        for t in _get(client, "card-ledger", member_id)["transactions"]:
            assert sum(ch.isdigit() for ch in t["card"]["masked_pan"]) <= 4


def test_card_ledger_is_stable_across_calls(client: TestClient) -> None:
    assert _get(client, "card-ledger", 2) == _get(client, "card-ledger", 2)


# --- CBS (UPI) ----------------------------------------------------------------


def test_cbs_returns_upi_with_utr(client: TestClient) -> None:
    body = _get(client, "cbs", 1)
    first = body["transactions"][0]
    assert body["system"] == "cbs"
    assert first["payee"]["name"] == "Swiggy"
    assert first["amount"]["value_paise"] == 48600
    assert first["payer_vpa"] == "rahul.m@okhdfc"
    assert first["payee_vpa"] == "swiggy@mockupi"
    assert first["status"] == "SUCCESS"
    assert len(first["utr"]) == 12 and first["utr"].isdigit()
    assert {t["payer_vpa"] for t in body["transactions"]} == {"rahul.m@okhdfc"}


def test_cbs_timestamps_and_failures(client: TestClient) -> None:
    statuses = set()
    for member_id in (1, 2, 3):
        for t in _get(client, "cbs", member_id)["transactions"]:
            statuses.add(t["status"])
            start = _dt(t["initiated_at"])
            assert start.utcoffset() == IST_OFFSET
            assert _dt(t["completed_at"]) - start == timedelta(seconds=3)
            if t["status"] == "FAILED":
                assert t["failure_reason"]
            else:
                assert t["failure_reason"] is None
    assert {"SUCCESS", "FAILED"} <= statuses


# --- both ---------------------------------------------------------------------


def test_the_two_systems_together_cover_every_transaction(client: TestClient) -> None:
    ids: list[int] = []
    for member_id in (1, 2, 3):
        for system in ("card-ledger", "cbs"):
            ids += [t["txn_id"] for t in _get(client, system, member_id)["transactions"]]
    assert len(ids) == len(set(ids)) == 504  # 500 + 4 demo rows for automatic resolution


@pytest.mark.parametrize("system", ["card-ledger", "cbs"])
def test_unknown_member_is_404(client: TestClient, system: str) -> None:
    assert client.get(f"/{system}/transactions", params={"member_id": 999}).status_code == 404


@pytest.mark.parametrize("system", ["card-ledger", "cbs"])
def test_member_id_is_required(client: TestClient, system: str) -> None:
    assert client.get(f"/{system}/transactions").status_code == 422
