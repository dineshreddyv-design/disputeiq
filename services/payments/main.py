"""Payments service (port 8200): the only writer of credits to the mock ledgers.

POST /credits always answers 200 with an `outcome` (POSTED, PENDING or REFUSED), so callers such
as the agent's request_credit tool handle one shape. Bad input is 422.
MVP: no service-to-service authentication; the caller states who it is and the rules check it.
"""

from collections.abc import Iterator
from datetime import date

from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from services.api.db import get_session
from services.api.enums import ActorType, CreditType
from services.http import service_client
from services.payments.ledger_client import HttpLedgerClient, LedgerClient
from services.payments.service import CreditRequest, Outcome, request_credit
from services.rules.config_loader import (
    CompensationConfig,
    TierConfig,
    compensation_config,
    tier_config,
)
from services.rules.tiering import AgentOutcome, AgentRecommendation, Signal
from services.settings import get_settings

app = FastAPI(title="DisputeIQ payments", version="0.1.0")


class RecommendationIn(BaseModel):
    outcome: AgentOutcome
    confidence: float = Field(ge=0, le=1)
    evidence_complete: bool
    signals: list[Signal] = Field(default_factory=list)


class CreditIn(BaseModel):
    case_id: str = Field(min_length=1, max_length=24)
    credit_type: CreditType
    amount_paise: int = Field(gt=0)
    requested_by_type: ActorType
    requested_by: str = Field(min_length=1, max_length=60)
    recommendation: RecommendationIn | None = None
    approvers: list[str] = Field(default_factory=list, max_length=5)
    rationale: str | None = Field(default=None, max_length=1000)


class CreditOut(BaseModel):
    outcome: Outcome
    case_id: str
    credit_type: CreditType
    amount_paise: int
    idempotency_key: str
    reasons: list[str]
    ledger_reference: str | None
    replayed: bool


def get_today() -> date:
    return get_settings().today()


def get_tier_config() -> TierConfig:
    return tier_config()


def get_compensation_config() -> CompensationConfig:
    return compensation_config()


def get_ledger() -> Iterator[LedgerClient]:
    with service_client(get_settings().mocks_url, 10.0) as http:
        yield HttpLedgerClient(http)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "payments"}


@app.post("/credits", response_model=CreditOut)
def post_credit(
    body: CreditIn,
    session: Session = Depends(get_session),
    today: date = Depends(get_today),
    config: TierConfig = Depends(get_tier_config),
    compensation: CompensationConfig = Depends(get_compensation_config),
    ledger: LedgerClient = Depends(get_ledger),
) -> CreditOut:
    rec = body.recommendation
    req = CreditRequest(
        case_id=body.case_id,
        credit_type=body.credit_type,
        amount_paise=body.amount_paise,
        requested_by_type=body.requested_by_type,
        requested_by=body.requested_by,
        recommendation=(
            None
            if rec is None
            else AgentRecommendation(
                rec.outcome, rec.confidence, rec.evidence_complete, frozenset(rec.signals)
            )
        ),
        approvers=tuple(body.approvers),
        rationale=body.rationale,
    )
    result = request_credit(
        session, req, today=today, config=config, ledger=ledger, compensation=compensation
    )
    return CreditOut(
        outcome=result.outcome,
        case_id=result.case_id,
        credit_type=result.credit_type,
        amount_paise=result.amount_paise,
        idempotency_key=result.idempotency_key,
        reasons=list(result.reasons),
        ledger_reference=result.ledger_reference,
        replayed=result.replayed,
    )
