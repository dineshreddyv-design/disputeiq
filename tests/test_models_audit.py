"""Data model and append-only audit log (Sprint 1 step 2)."""

from datetime import date

import pytest
from sqlalchemy import Engine, delete, inspect, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from services.api.audit import AuditLogImmutableError, record_event
from services.api.db import resolve_url
from services.api.enums import (
    ActorType,
    DisputeState,
    InstrumentType,
    ReasonCode,
    RefundStatus,
    TxnStatus,
)
from services.api.models import AuditEvent, Dispute, Instrument, Member, Merchant, Transaction
from services.settings import REPO_ROOT
from tests.conftest import run_alembic

TABLES = {"members", "instruments", "merchants", "transactions", "disputes", "audit_events"}


def _audit(session: Session) -> AuditEvent:
    ev = record_event(
        session,
        actor_type=ActorType.SYSTEM,
        actor_id="test",
        action="CASE_CREATED",
        case_id="DSP-2026-000001",
        inputs={"amount_paise": 48600},
        rationale="unit test",
    )
    session.commit()
    return ev


# --- schema ---------------------------------------------------------------


def test_migration_creates_all_tables(engine: Engine) -> None:
    assert set(inspect(engine).get_table_names()) >= TABLES


def test_downgrade_and_upgrade_round_trip(engine: Engine) -> None:
    run_alembic(engine, "downgrade", "base")
    assert not TABLES & set(inspect(engine).get_table_names())
    run_alembic(engine, "upgrade", "head")
    assert set(inspect(engine).get_table_names()) >= TABLES


def test_full_object_graph_round_trips(session: Session) -> None:
    member = Member(display_name="Rahul M.", account_opened_on=date(2021, 3, 1))
    card = Instrument(
        member=member,
        type=InstrumentType.CREDIT_CARD,
        masked_id="••8812",
        network="VISA",
        label="Credit card",
    )
    merchant = Merchant(name="BigBasket", mcc="5411", acquirer="HDFC Bank")
    txn = Transaction(
        instrument=card,
        merchant=merchant,
        amount_paise=234000,
        txn_date=date(2026, 11, 5),
        status=TxnStatus.SETTLED,
        rrn_or_utr="630912345678",
    )
    dispute = Dispute(
        case_id="DSP-2026-000001",
        transaction=txn,
        member_id=1,
        reason_code=ReasonCode.NOT_RECEIVED,
        tat_due_date=date(2026, 11, 11),
        submitted_on=date(2026, 11, 6),
        disputed_amount_paise=234000,
    )
    session.add_all([member, dispute])
    session.commit()

    got = session.get(Dispute, dispute.id)
    assert got is not None
    assert got.state is DisputeState.SUBMITTED
    assert got.credited_amount_paise == 0
    assert got.transaction.refund_status is RefundStatus.NONE
    assert got.transaction.instrument.masked_id == "••8812"


def test_enum_columns_reject_unknown_values(session: Session) -> None:
    session.add(Member(display_name="X", account_opened_on=date(2020, 1, 1)))
    session.commit()
    with pytest.raises(DBAPIError):
        session.execute(
            text(
                "INSERT INTO instruments (member_id, type, masked_id, label) "
                "VALUES (1, 'WALLET', '••0001', 'Wallet')"
            )
        )
    session.rollback()


def test_amount_must_be_positive(session: Session) -> None:
    with pytest.raises(DBAPIError):
        session.execute(
            text(
                "INSERT INTO transactions (instrument_id, merchant_id, amount_paise, currency, "
                "txn_date, status, rrn_or_utr, refund_status) "
                "VALUES (1, 1, 0, 'INR', '2026-11-06', 'SETTLED', 'X1', 'NONE')"
            )
        )
    session.rollback()


# --- PII: card numbers masked (rule 8) ------------------------------------


@pytest.mark.parametrize(
    "masked", ["4111111111118812", "4111 1111 1111 8812", "4111-xx-8812", "9876543210@ybl"]
)
def test_masked_id_rejects_full_numbers(masked: str) -> None:
    with pytest.raises(ValueError, match="last 4"):
        Instrument(type=InstrumentType.DEBIT_CARD, masked_id=masked, label="Debit card")


@pytest.mark.parametrize("masked", ["••8812", "••4417", "rahul.m@okhdfc"])
def test_masked_id_accepts_masked_values(masked: str) -> None:
    assert Instrument(type=InstrumentType.UPI, masked_id=masked, label="UPI").masked_id == masked


# --- audit log is append-only (rule 5) ------------------------------------


def test_audit_append_works(session: Session) -> None:
    ev = _audit(session)
    assert ev.id is not None
    assert ev.created_at is not None
    assert session.query(AuditEvent).count() == 1


def test_orm_update_is_blocked(session: Session) -> None:
    ev = _audit(session)
    ev.rationale = "tampered"
    with pytest.raises(AuditLogImmutableError):
        session.commit()
    session.rollback()


def test_orm_delete_is_blocked(session: Session) -> None:
    ev = _audit(session)
    session.delete(ev)
    with pytest.raises(AuditLogImmutableError):
        session.commit()
    session.rollback()


def test_bulk_update_is_blocked_by_database(session: Session) -> None:
    _audit(session)
    with pytest.raises(DBAPIError, match="append-only"):
        session.execute(update(AuditEvent).values(rationale="tampered"))
    session.rollback()


def test_bulk_delete_is_blocked_by_database(session: Session) -> None:
    _audit(session)
    with pytest.raises(DBAPIError, match="append-only"):
        session.execute(delete(AuditEvent))
    session.rollback()


@pytest.mark.parametrize(
    "sql", ["UPDATE audit_events SET action = 'X'", "DELETE FROM audit_events"]
)
def test_raw_sql_is_blocked_by_database(engine: Engine, session: Session, sql: str) -> None:
    _audit(session)
    with pytest.raises(DBAPIError, match="append-only"), engine.begin() as conn:
        conn.execute(text(sql))
    with engine.connect() as conn:
        assert conn.execute(text("SELECT action FROM audit_events")).scalar_one() == "CASE_CREATED"


# --- config ---------------------------------------------------------------


def test_relative_sqlite_path_resolves_to_repo_root() -> None:
    url = resolve_url("sqlite:///data/disputeiq.db")
    assert url == f"sqlite:///{(REPO_ROOT / 'data' / 'disputeiq.db').as_posix()}"
