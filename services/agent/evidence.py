"""Evidence check for Tier 1: do the (mock) bank systems back the member up?

`fetch_ledger_view` reads the card ledger or core banking over HTTP; `assess` is pure and decides.
Evidence is "complete" only when a bank system shows the problem itself:
- FAILED_TXN: the ledger shows the payment FAILED.
- DUPLICATE_OR_WRONG_AMOUNT: the ledger shows another payment with the same instrument, merchant,
  amount and day, and that twin is not disputed too (one duplicate is refunded once).
- CREDIT_NOT_PROCESSED: the ledger shows a refund the merchant started that never arrived (PENDING).
- NOT_RECEIVED, RECURRING_AFTER_CANCEL: the ledgers cannot show this; the merchant must confirm
  (merchant contact comes in a later sprint), so these go to a human.
The member's own words are never evidence here: only bank-system records are.
"""

from collections.abc import Collection
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from services.api.enums import InstrumentType, ReasonCode

Record = dict[str, Any]


@dataclass(frozen=True)
class Evidence:
    complete: bool
    findings: tuple[str, ...]  # machine-readable, for the audit log and the analyst


@dataclass(frozen=True)
class LedgerView:
    source: str  # "cbs" or "card-ledger"
    txn: Record | None  # the disputed payment as the bank system reports it
    others: tuple[Record, ...]  # the member's other payments on the same system


class MocksReader(Protocol):
    def member_transactions(self, source: str, member_id: int) -> list[Record]: ...


class HttpMocksReader:
    def __init__(self, http: httpx.Client) -> None:
        self._http = http

    def member_transactions(self, source: str, member_id: int) -> list[Record]:
        resp = self._http.get(f"/{source}/transactions", params={"member_id": member_id})
        resp.raise_for_status()
        return list(resp.json()["transactions"])


def source_for(instrument: InstrumentType) -> str:
    return "cbs" if instrument is InstrumentType.UPI else "card-ledger"


def fetch_ledger_view(
    reader: MocksReader, instrument: InstrumentType, member_id: int, txn_id: int
) -> LedgerView:
    source = source_for(instrument)
    records = reader.member_transactions(source, member_id)
    txn = next((r for r in records if r["txn_id"] == txn_id), None)
    return LedgerView(source, txn, tuple(r for r in records if r["txn_id"] != txn_id))


def assess(reason: ReasonCode, view: LedgerView, disputed_txn_ids: Collection[int]) -> Evidence:
    """`disputed_txn_ids`: the member's other transactions that already have a dispute."""
    if view.txn is None:
        return Evidence(False, ("TRANSACTION_NOT_FOUND_IN_LEDGER",))
    txn = view.txn
    if reason is ReasonCode.FAILED_TXN:
        status = str(txn["status"])
        return Evidence(status == "FAILED", (f"LEDGER_STATUS_{status}",))
    if reason is ReasonCode.DUPLICATE_OR_WRONG_AMOUNT:
        return _duplicate(txn, view.others, disputed_txn_ids)
    if reason is ReasonCode.CREDIT_NOT_PROCESSED:
        refund = str(txn["refund"]["status"])
        return Evidence(refund == "PENDING", (f"LEDGER_REFUND_{refund}",))
    return Evidence(False, ("NEEDS_MERCHANT_CONFIRMATION",))


def _duplicate(txn: Record, others: tuple[Record, ...], disputed: Collection[int]) -> Evidence:
    twins = [o for o in others if _same_payment(txn, o)]
    if not twins:
        return Evidence(False, ("NO_DUPLICATE_IN_LEDGER",))
    free = [t for t in twins if t["txn_id"] not in disputed]
    if not free:
        return Evidence(False, ("DUPLICATE_PAIR_ALREADY_DISPUTED",))
    return Evidence(True, (f"DUPLICATE_OF_TXN_{free[0]['txn_id']}",))


def _same_payment(a: Record, b: Record) -> bool:
    return (
        _instrument(a) == _instrument(b)
        and _merchant(a) == _merchant(b)
        and a["amount"]["value_paise"] == b["amount"]["value_paise"]
        and _day(a) == _day(b)
        and str(b["status"]) not in ("FAILED", "REVERSED")
    )


def _instrument(r: Record) -> str:
    return str(r["card"]["masked_pan"]) if "card" in r else str(r["payer_vpa"])


def _merchant(r: Record) -> str:
    return str((r.get("merchant") or r.get("payee"))["name"])


def _day(r: Record) -> str:
    return str(r.get("authorized_at") or r.get("initiated_at"))[:10]
