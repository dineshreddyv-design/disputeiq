"""Deterministic event times for mock bank systems, derived from the transaction id and date.

The seed stores only a transaction date; real systems report timestamps. Each transaction gets a
stable time of day (08:00-22:00 IST). Cards clear in the nightly batch and settle next morning.
"""

from datetime import date, datetime, time, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")

_DAY_START_MIN = 8 * 60
_DAY_SPAN_MIN = 14 * 60
_CLEARING_BATCH = time(22, 30)
_SETTLEMENT_RUN = time(6, 0)
_UPI_COMPLETION = timedelta(seconds=3)


def event_time(txn_id: int, txn_date: date) -> datetime:
    """Stable pseudo-random time of day for a transaction (same id -> same time)."""
    minute = _DAY_START_MIN + (txn_id * 7919) % _DAY_SPAN_MIN
    second = (txn_id * 104729) % 60
    return datetime.combine(txn_date, time(minute // 60, minute % 60, second), tzinfo=IST)


def card_cleared_at(txn_date: date) -> datetime:
    return datetime.combine(txn_date, _CLEARING_BATCH, tzinfo=IST)


def card_settled_at(txn_date: date) -> datetime:
    return datetime.combine(txn_date + timedelta(days=1), _SETTLEMENT_RUN, tzinfo=IST)


def upi_completed_at(initiated: datetime) -> datetime:
    return initiated + _UPI_COMPLETION


def auth_code(txn_id: int) -> str:
    """6-character card authorisation code."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ0123456789"
    n, out = txn_id * 2654435761, []
    for _ in range(6):
        n, r = divmod(n, len(alphabet))
        out.append(alphabet[r])
    return "".join(out)
