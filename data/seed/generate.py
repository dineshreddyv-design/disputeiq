"""Deterministic seed generation. Pure: builds model objects with fixed ids, touches no database."""

import random
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta

from data.seed.catalog import (
    ANCHOR,
    INSTRUMENTS,
    MEMBERS,
    MERCHANTS,
    RANDOM_SEED,
    RANDOM_TXN_COUNTS,
    WINDOW_DAYS,
    InstrumentSpec,
)
from services.api.enums import (
    ActorType,
    DisputeState,
    InstrumentType,
    ReasonCode,
    RefundStatus,
    TxnStatus,
)
from services.api.models import AuditEvent, Dispute, Instrument, Member, Merchant, Transaction

WINDOW_START = ANCHOR - timedelta(days=WINDOW_DAYS - 1)
RAHUL = 1
# Rahul's generated history stays before his fixed rows, so his list opens exactly like the mockup.
RAHUL_RANDOM_LAST_DAY = date(2026, 10, 26)
SEEDED_AT = datetime(2026, 8, 1, tzinfo=UTC)

OPEN_CASE_ID = "DSP-2026-001042"


@dataclass(frozen=True)
class _Fixed:
    """A transaction the mockup shows; must appear exactly as specified."""

    key: str
    instrument_id: int
    merchant: str
    rupees: int
    txn_date: date
    status: TxnStatus = TxnStatus.SETTLED
    refund_status: RefundStatus = RefundStatus.NONE
    refunded_on: date | None = None


RAHUL_FIXED = (
    _Fixed("swiggy", 3, "Swiggy", 486, date(2026, 11, 6)),
    _Fixed("bigbasket", 1, "BigBasket", 2340, date(2026, 11, 5)),
    _Fixed("uber", 3, "Uber", 312, date(2026, 11, 4)),
    _Fixed(
        "myntra",
        1,
        "Myntra",
        1899,
        date(2026, 11, 3),
        refund_status=RefundStatus.FULL,
        refunded_on=date(2026, 11, 4),
    ),
    # Order cancelled by the merchant, refund never arrived.
    _Fixed("amazon", 2, "Amazon.in", 10000, date(2026, 10, 28), refund_status=RefundStatus.PENDING),
    _Fixed("airtel", 3, "Airtel", 299, date(2026, 10, 27)),  # has an open dispute
    # Demo rows for automatic resolution. Older than the mockup rows, so the list opens the same.
    # Tier 0: a ₹99 UPI payment that was debited but failed.
    _Fixed("zepto_failed", 3, "Zepto", 99, date(2026, 10, 25), status=TxnStatus.FAILED),
    # Tier 1: the same Netflix charge posted twice on one day (evidence of a duplicate).
    _Fixed("netflix_dup_1", 1, "Netflix", 649, date(2026, 10, 22)),
    _Fixed("netflix_dup_2", 1, "Netflix", 649, date(2026, 10, 22)),
    # Tier 2: above the agent's ₹25,000 limit, so an analyst decides.
    _Fixed("croma", 1, "Croma", 30000, date(2026, 10, 24)),
)


@dataclass
class SeedData:
    members: list[Member] = field(default_factory=list)
    merchants: list[Merchant] = field(default_factory=list)
    instruments: list[Instrument] = field(default_factory=list)
    transactions: list[Transaction] = field(default_factory=list)
    disputes: list[Dispute] = field(default_factory=list)
    audit_events: list[AuditEvent] = field(default_factory=list)


@dataclass
class _Row:
    member_id: int
    instrument_id: int
    merchant: str
    paise: int
    txn_date: date
    status: TxnStatus
    refund_status: RefundStatus
    refunded_on: date | None
    fixed_key: str | None = None


def build() -> SeedData:
    rng = random.Random(RANDOM_SEED)
    data = SeedData()
    data.members = [
        Member(
            id=m.id,
            display_name=m.display_name,
            account_opened_on=m.account_opened_on,
            fraud_flag=False,
            created_at=SEEDED_AT,
        )
        for m in MEMBERS
    ]
    data.merchants = [
        Merchant(id=i, name=m.name, mcc=m.mcc, acquirer=m.acquirer)
        for i, m in enumerate(MERCHANTS, start=1)
    ]
    data.instruments = [
        Instrument(
            id=s.id,
            member_id=s.member_id,
            type=s.type,
            masked_id=s.masked_id,
            network=s.network,
            label=s.label,
        )
        for s in INSTRUMENTS
    ]

    rows = [_fixed_row(f) for f in RAHUL_FIXED]
    for member in MEMBERS:
        rows += _random_rows(rng, member.id, member.account_opened_on)

    merchant_ids = {m.name: m.id for m in data.merchants}
    by_key: dict[str, Transaction] = {}
    # Ids and RRN/UTRs follow time order, like a real ledger.
    rows.sort(key=lambda r: (r.txn_date, r.member_id, r.instrument_id, r.merchant, r.paise))
    for txn_id, r in enumerate(rows, start=1):
        txn = Transaction(
            id=txn_id,
            instrument_id=r.instrument_id,
            merchant_id=merchant_ids[r.merchant],
            amount_paise=r.paise,
            currency="INR",
            txn_date=r.txn_date,
            status=r.status,
            rrn_or_utr=_reference(r.txn_date, txn_id),
            refund_status=r.refund_status,
            refunded_on=r.refunded_on,
        )
        data.transactions.append(txn)
        if r.fixed_key:
            by_key[r.fixed_key] = txn

    _add_open_dispute(data, by_key["airtel"])
    return data


def _fixed_row(f: _Fixed) -> _Row:
    return _Row(
        member_id=RAHUL,
        instrument_id=f.instrument_id,
        merchant=f.merchant,
        paise=f.rupees * 100,
        txn_date=f.txn_date,
        status=f.status,
        refund_status=f.refund_status,
        refunded_on=f.refunded_on,
        fixed_key=f.key,
    )


def _random_rows(rng: random.Random, member_id: int, opened_on: date) -> list[_Row]:
    start = max(WINDOW_START, opened_on)
    end = RAHUL_RANDOM_LAST_DAY if member_id == RAHUL else ANCHOR
    span = (end - start).days
    instruments = [i for i in INSTRUMENTS if i.member_id == member_id]
    weights = [m.weight for m in MERCHANTS]
    rows = []
    for _ in range(RANDOM_TXN_COUNTS[member_id]):
        merchant = rng.choices(MERCHANTS, weights=weights)[0]
        options = [i for i in instruments if i.type in merchant.rails] or instruments
        inst = rng.choice(options)
        txn_date = start + timedelta(days=rng.randint(0, span))
        rupees = rng.randint(merchant.min_rupees, merchant.max_rupees)
        paise = rupees * 100 + rng.choice((0, 0, 0, 50))
        status, refund, refunded_on = _outcome(rng, inst, txn_date)
        rows.append(
            _Row(member_id, inst.id, merchant.name, paise, txn_date, status, refund, refunded_on)
        )
    return rows


def _outcome(
    rng: random.Random, inst: InstrumentSpec, txn_date: date
) -> tuple[TxnStatus, RefundStatus, date | None]:
    """Mostly settled; cards from the last day are still authorised; a few failures/refunds."""
    if inst.type is not InstrumentType.UPI and (ANCHOR - txn_date).days <= 1:
        return TxnStatus.AUTHORIZED, RefundStatus.NONE, None
    roll = rng.random()
    if inst.type is InstrumentType.UPI and roll < 0.02:
        return TxnStatus.FAILED, RefundStatus.NONE, None
    if roll < 0.06:
        refunded_on = min(txn_date + timedelta(days=rng.randint(2, 7)), ANCHOR)
        return TxnStatus.SETTLED, RefundStatus.FULL, refunded_on
    if roll < 0.07:
        return TxnStatus.SETTLED, RefundStatus.PENDING, None
    return TxnStatus.SETTLED, RefundStatus.NONE, None


def _reference(txn_date: date, seq: int) -> str:
    """12-digit RRN/UTR: last digit of year, day of year, then a sequence number."""
    return f"{txn_date.year % 10}{txn_date.timetuple().tm_yday:03d}{seq:08d}"


def _add_open_dispute(data: SeedData, txn: Transaction) -> None:
    submitted = datetime.combine(date(2026, 10, 29), time(4, 45), tzinfo=UTC)  # 10:15 IST
    data.disputes.append(
        Dispute(
            id=1,
            case_id=OPEN_CASE_ID,
            transaction_id=txn.id,
            member_id=RAHUL,
            reason_code=ReasonCode.NOT_RECEIVED,  # recharge not credited
            tier=1,
            state=DisputeState.INVESTIGATING,
            # Placeholder until TAT rules are configured (later sprint).
            tat_due_date=date(2026, 11, 28),
            submitted_on=submitted.date(),
            disputed_amount_paise=txn.amount_paise,
            credited_amount_paise=0,
            created_at=submitted,
            updated_at=submitted,
        )
    )
    data.audit_events.append(
        AuditEvent(
            case_id=OPEN_CASE_ID,
            actor_type=ActorType.MEMBER,
            actor_id=f"member:{RAHUL}",
            action="CASE_SUBMITTED",
            inputs={"transaction_id": txn.id, "reason_code": ReasonCode.NOT_RECEIVED.value},
            outputs={"state": DisputeState.SUBMITTED.value},
            rationale="Synthetic seed data",
            created_at=submitted,
        )
    )
