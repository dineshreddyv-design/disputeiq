"""Talks to the MOCK bank ledgers over HTTP. Payments is the only caller."""

from dataclasses import dataclass
from typing import Protocol

import httpx

from services.api.enums import InstrumentType, Ledger

_PATHS = {Ledger.CARD: "/card-ledger/credits", Ledger.CBS: "/cbs/credits"}


def ledger_for(instrument: InstrumentType) -> Ledger:
    return Ledger.CBS if instrument is InstrumentType.UPI else Ledger.CARD


@dataclass(frozen=True)
class Posting:
    reference: str
    replayed: bool  # the ledger had already posted this key


class LedgerError(RuntimeError):
    """The ledger did not confirm the credit (down, timed out, or refused it)."""


class LedgerClient(Protocol):
    def post_credit(
        self,
        ledger: Ledger,
        *,
        idempotency_key: str,
        case_id: str,
        transaction_id: int,
        amount_paise: int,
    ) -> Posting: ...


class HttpLedgerClient:
    def __init__(self, http: httpx.Client) -> None:
        self._http = http

    def post_credit(
        self,
        ledger: Ledger,
        *,
        idempotency_key: str,
        case_id: str,
        transaction_id: int,
        amount_paise: int,
    ) -> Posting:
        body = {
            "idempotency_key": idempotency_key,
            "case_id": case_id,
            "transaction_id": transaction_id,
            "amount_paise": amount_paise,
        }
        try:
            resp = self._http.post(_PATHS[ledger], json=body)
        except httpx.HTTPError as exc:
            raise LedgerError(f"{ledger} ledger unreachable: {type(exc).__name__}") from exc
        if resp.status_code not in (200, 201):
            raise LedgerError(f"{ledger} ledger refused: HTTP {resp.status_code}")
        data = resp.json()
        return Posting(reference=data["reference"], replayed=bool(data["replayed"]))
