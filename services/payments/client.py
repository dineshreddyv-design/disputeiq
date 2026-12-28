"""How other services ask payments for a credit: over HTTP, so payments stays the only writer.

Used by the agent pipeline (rules and agent credits) and by the analyst workbench (human credits).
"""

from typing import Any, Protocol

import httpx


class PaymentsClient(Protocol):
    def request_credit(self, body: dict[str, Any]) -> dict[str, Any]: ...


class HttpPaymentsClient:
    def __init__(self, http: httpx.Client) -> None:
        self._http = http

    def request_credit(self, body: dict[str, Any]) -> dict[str, Any]:
        resp = self._http.post("/credits", json=body)
        resp.raise_for_status()
        return dict(resp.json())
