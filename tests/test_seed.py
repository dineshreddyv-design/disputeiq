"""Synthetic seed data (Sprint 1 step 3)."""

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from data.seed.catalog import ANCHOR, MEMBERS, WINDOW_DAYS
from data.seed.generate import OPEN_CASE_ID, build
from data.seed.load import load
from services.api.enums import DisputeState, InstrumentType, RefundStatus
from services.api.models import AuditEvent, Dispute, Instrument, Member, Merchant, Transaction


def _snapshot(session: Session) -> list[tuple]:
    rows = session.scalars(select(Transaction).order_by(Transaction.id)).all()
    return [
        (
            t.id,
            t.instrument_id,
            t.merchant_id,
            t.amount_paise,
            t.txn_date,
            t.status,
            t.rrn_or_utr,
            t.refund_status,
            t.refunded_on,
        )
        for t in rows
    ]


def _rahul_newest(session: Session, n: int) -> list[Transaction]:
    stmt = (
        select(Transaction)
        .join(Instrument)
        .where(Instrument.member_id == 1)
        .order_by(Transaction.txn_date.desc(), Transaction.id.desc())
        .limit(n)
    )
    return list(session.scalars(stmt))


def test_generation_is_deterministic() -> None:
    a, b = build(), build()
    key = [(t.id, t.amount_paise, t.txn_date, t.rrn_or_utr) for t in a.transactions]
    assert key == [(t.id, t.amount_paise, t.txn_date, t.rrn_or_utr) for t in b.transactions]


def test_seed_is_idempotent(session: Session) -> None:
    first = load(session)
    snap = _snapshot(session)
    second = load(session)
    assert first == second
    assert snap == _snapshot(session)
    assert second["audit_events"] == 1


def test_counts(session: Session) -> None:
    c = load(session)
    assert c["members"] == 3
    assert c["instruments"] == 7
    assert 450 <= c["transactions"] <= 550
    assert c["disputes"] == 1


def test_rahul_has_the_three_mockup_instruments(session: Session) -> None:
    load(session)
    rahul = session.get(Member, 1)
    assert rahul is not None and rahul.display_name == "Rahul M."
    got = {(i.type, i.masked_id) for i in rahul.instruments}
    assert (InstrumentType.CREDIT_CARD, "••8812") in got
    assert (InstrumentType.DEBIT_CARD, "••4417") in got
    assert InstrumentType.UPI in {t for t, _ in got}


def test_rahul_list_opens_like_the_mockup(session: Session) -> None:
    load(session)
    expected = [
        ("Swiggy", 48600, date(2026, 11, 6), InstrumentType.UPI),
        ("BigBasket", 234000, date(2026, 11, 5), InstrumentType.CREDIT_CARD),
        ("Uber", 31200, date(2026, 11, 4), InstrumentType.UPI),
        ("Myntra", 189900, date(2026, 11, 3), InstrumentType.CREDIT_CARD),
        ("Amazon.in", 1000000, date(2026, 10, 28), InstrumentType.DEBIT_CARD),
        ("Airtel", 29900, date(2026, 10, 27), InstrumentType.UPI),
    ]
    got = [
        (t.merchant.name, t.amount_paise, t.txn_date, t.instrument.type)
        for t in _rahul_newest(session, 6)
    ]
    assert got == expected


def test_mockup_row_states(session: Session) -> None:
    load(session)
    rows = {t.merchant.name: t for t in _rahul_newest(session, 6)}
    assert rows["Myntra"].refund_status is RefundStatus.FULL
    assert rows["Myntra"].refunded_on == date(2026, 11, 4)
    assert rows["Amazon.in"].refund_status is RefundStatus.PENDING
    assert rows["Amazon.in"].refunded_on is None
    dispute = session.scalar(select(Dispute).where(Dispute.case_id == OPEN_CASE_ID))
    assert dispute is not None
    assert dispute.transaction_id == rows["Airtel"].id
    assert dispute.state is DisputeState.INVESTIGATING
    assert session.scalar(select(AuditEvent).where(AuditEvent.case_id == OPEN_CASE_ID))


def test_all_transactions_inside_window_and_after_account_opening(session: Session) -> None:
    load(session)
    opened = {m.id: m.account_opened_on for m in MEMBERS}
    window_start = ANCHOR - timedelta(days=WINDOW_DAYS - 1)
    for t in session.scalars(select(Transaction)):
        assert window_start <= t.txn_date <= ANCHOR
        assert t.txn_date >= opened[t.instrument.member_id]
        if t.refunded_on is not None:
            assert t.txn_date <= t.refunded_on <= ANCHOR


def test_every_member_and_instrument_type_is_represented(session: Session) -> None:
    load(session)
    member_ids = {t.instrument.member_id for t in session.scalars(select(Transaction))}
    assert member_ids == {1, 2, 3}
    types = {t.instrument.type for t in session.scalars(select(Transaction))}
    assert types == set(InstrumentType)
    assert session.query(Merchant).count() >= 20


def test_no_unmasked_numbers_anywhere(session: Session) -> None:
    load(session)
    for inst in session.scalars(select(Instrument)):
        assert sum(ch.isdigit() for ch in inst.masked_id) <= 4


def test_references_are_unique_12_digit(session: Session) -> None:
    load(session)
    refs = [t.rrn_or_utr for t in session.scalars(select(Transaction))]
    assert len(refs) == len(set(refs))
    assert all(len(r) == 12 and r.isdigit() for r in refs)
