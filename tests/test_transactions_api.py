"""GET /members/{id}/transactions (Sprint 1 step 5)."""

from collections.abc import Callable, Iterator
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.api.db import get_session
from services.api.main import app
from services.api.transactions import get_today, parse_amount_paise

TODAY = date(2026, 11, 6)


@pytest.fixture
def client(client_for: Callable[[FastAPI], TestClient]) -> Iterator[TestClient]:
    app.dependency_overrides[get_today] = lambda: TODAY
    yield client_for(app)
    app.dependency_overrides.pop(get_session, None)
    app.dependency_overrides.pop(get_today, None)


def _get(client: TestClient, member_id: int = 1, **params: object) -> dict:
    res = client.get(f"/members/{member_id}/transactions", params=params)
    assert res.status_code == 200, res.text
    return res.json()


def _all(client: TestClient, member_id: int = 1, **params: object) -> list[dict]:
    items, cursor = [], None
    while True:
        body = (
            _get(client, member_id, cursor=cursor, **params)
            if cursor
            else _get(client, member_id, **params)
        )
        items += body["items"]
        cursor = body["next_cursor"]
        if not cursor:
            return items


def test_first_page_matches_the_mockup(client: TestClient) -> None:
    items = _get(client, limit=6)["items"]
    got = [
        (
            i["merchant"]["name"],
            i["amount_paise"],
            i["instrument"]["type"],
            i["dispute_eligibility"]["status"],
        )
        for i in items
    ]
    assert got == [
        ("Swiggy", 48600, "UPI", "ELIGIBLE"),
        ("BigBasket", 234000, "CREDIT_CARD", "ELIGIBLE"),
        ("Uber", 31200, "UPI", "ELIGIBLE"),
        ("Myntra", 189900, "CREDIT_CARD", "REFUNDED"),
        ("Amazon.in", 1000000, "DEBIT_CARD", "ELIGIBLE"),
        ("Airtel", 29900, "UPI", "DISPUTE_OPEN"),
    ]
    assert items[3]["dispute_eligibility"]["refunded_on"] == "2026-11-04"
    assert items[5]["dispute_eligibility"]["case_id"] == "DSP-2026-001042"
    assert items[1]["instrument"]["masked_id"] == "••8812"


def test_default_page_size_and_cursor(client: TestClient) -> None:
    body = _get(client)
    assert len(body["items"]) == 20
    assert body["next_cursor"]


def test_pagination_walks_every_row_once_in_order(client: TestClient) -> None:
    items = _all(client, limit=7)
    ids = [i["id"] for i in items]
    assert len(ids) == len(set(ids)) == 224  # Rahul's 6 mockup + 4 demo rows + 214 generated
    keys = [(i["txn_date"], i["id"]) for i in items]
    assert keys == sorted(keys, reverse=True)


@pytest.mark.parametrize("instrument", ["CREDIT_CARD", "DEBIT_CARD", "UPI"])
def test_instrument_filter(client: TestClient, instrument: str) -> None:
    items = _all(client, instrument=instrument, limit=100)
    assert items
    assert {i["instrument"]["type"] for i in items} == {instrument}


def test_filters_add_up_to_everything(client: TestClient) -> None:
    total = len(_all(client, limit=100))
    parts = sum(
        len(_all(client, instrument=t, limit=100)) for t in ("CREDIT_CARD", "DEBIT_CARD", "UPI")
    )
    assert parts == total


def test_search_by_merchant_is_case_insensitive(client: TestClient) -> None:
    items = _all(client, q="swig", limit=100)
    assert items and {i["merchant"]["name"] for i in items} == {"Swiggy"}


@pytest.mark.parametrize("q", ["2340", "2,340", "₹2,340", "2340.00"])
def test_search_by_amount(client: TestClient, q: str) -> None:
    items = _all(client, q=q, limit=100)
    assert any(i["merchant"]["name"] == "BigBasket" for i in items)
    assert all(i["amount_paise"] == 234000 for i in items)


def test_search_combines_with_filter(client: TestClient) -> None:
    assert _all(client, q="486", instrument="CREDIT_CARD", limit=100) == []
    upi = _all(client, q="486", instrument="UPI", limit=100)
    assert [i["merchant"]["name"] for i in upi][:1] == ["Swiggy"]


def test_search_with_no_match_is_empty(client: TestClient) -> None:
    body = _get(client, q="no-such-merchant")
    assert body["items"] == [] and body["next_cursor"] is None


def test_search_treats_wildcards_literally(client: TestClient) -> None:
    assert _get(client, q="%")["items"] == []


def test_every_eligibility_outcome_appears_in_seed(client: TestClient) -> None:
    statuses = set()
    for member_id in (1, 2, 3):
        statuses |= {i["dispute_eligibility"]["status"] for i in _all(client, member_id, limit=100)}
    assert statuses == {"ELIGIBLE", "REFUNDED", "DISPUTE_OPEN", "TOO_OLD", "NOT_SETTLED"}


def test_members_only_see_their_own_transactions(client: TestClient) -> None:
    rahul = {i["id"] for i in _all(client, 1, limit=100)}
    priya = {i["id"] for i in _all(client, 2, limit=100)}
    assert rahul and priya and not rahul & priya


def test_unknown_member_404(client: TestClient) -> None:
    assert client.get("/members/999/transactions").status_code == 404


@pytest.mark.parametrize(
    "params",
    [{"cursor": "not-a-cursor"}, {"instrument": "WALLET"}, {"limit": 0}, {"limit": 101}],
)
def test_bad_parameters_are_rejected(client: TestClient, params: dict) -> None:
    assert client.get("/members/1/transactions", params=params).status_code in (400, 422)


@pytest.mark.parametrize(
    ("text", "paise"),
    [("486", 48600), ("₹2,340", 234000), ("10,000.00", 1000000), ("380.5", 38050), ("abc", None)],
)
def test_parse_amount(text: str, paise: int | None) -> None:
    assert parse_amount_paise(text) == paise
