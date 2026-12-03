"""Automatic resolution: what happens to a case after the member files it.

    SUBMITTED --classify--> TRIAGED --rules pick the tier-->
      Tier 0: payments credits instantly (rules)              -> APPROVED
      Tier 1: INVESTIGATING -> evidence check -> DECISION_PENDING
              -> agent recommends approve, payments re-checks -> APPROVED
              -> otherwise the case waits for a human (Tier 2 or 3)
      Tier 2 / 3, any problem, switch OFF                      -> DECISION_PENDING (human queue)

Hard limits, whatever the model says:
- The model only labels the case. Its label can send a case to a human, never away from one.
- Agents never decline: no path here leads to DECLINED.
- Only services/payments moves money (over HTTP); it re-checks every rule and may refuse.
- Every step writes an audit event.

Crash safety: each step commits before the next starts. `resume_case` picks up a case left half way
(Tier 0 still TRIAGED, Tier 1 still INVESTIGATING, or a credit not yet confirmed) and finishes it;
credits are idempotent, so finishing twice never pays twice.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date
from typing import Any, Protocol

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from services.agent.classify import Classification, classify_dispute
from services.agent.claude_cli import UsageLimitError
from services.agent.evidence import Evidence, MocksReader, assess, fetch_ledger_view
from services.api.audit import record_event
from services.api.cases.facts import triage_facts
from services.api.cases.state_machine import move_case
from services.api.enums import ActorType, CreditType, DisputeState
from services.api.models import AuditEvent, Credit, Dispute, Transaction
from services.rules.config_loader import AutomationConfig, TierConfig
from services.rules.routing import classifier_signals
from services.rules.tiering import (
    AgentOutcome,
    AgentRecommendation,
    Signal,
    TierDecision,
    TriageFacts,
    agent_may_resolve,
    triage_tier,
)

S = DisputeState
RULES = "rules"
CLASSIFIER = "agent:classifier"
RESOLVER = "agent:resolver_v1"
_PIPELINE_ACTORS = (ActorType.RULES, ActorType.AGENT)

Classifier = Callable[[dict[str, Any], str], Classification]


class PaymentsClient(Protocol):
    def request_credit(self, body: dict[str, Any]) -> dict[str, Any]: ...


class HttpPaymentsClient:
    def __init__(self, http: httpx.Client) -> None:
        self._http = http

    def request_credit(self, body: dict[str, Any]) -> dict[str, Any]:
        resp = self._http.post("/credits", json=body)
        resp.raise_for_status()
        return dict(resp.json())


@dataclass(frozen=True)
class Deps:
    today: date
    tiers: TierConfig
    automation: AutomationConfig
    payments: PaymentsClient
    mocks: MocksReader
    classify: Classifier = classify_dispute


# --- entry points ---------------------------------------------------------------


def process_case(session: Session, case_id: str, deps: Deps) -> DisputeState:
    """Take a SUBMITTED case as far as it can go automatically. Returns the state it ends in."""
    dispute = _load(session, case_id)
    if dispute.state is not S.SUBMITTED:
        return resume_case(session, case_id, deps)
    if not deps.automation.auto_resolution:
        return _switch_off(session, dispute, deps)

    classification = _classify(session, dispute, deps)
    signals = (
        classifier_signals(classification.category.value, dispute.reason_code, deps.automation)
        if classification
        else frozenset()
    )
    decision = triage_tier(_facts(session, dispute, deps, signals), deps.tiers)
    if classification is None and decision.tier < 2:
        decision = TierDecision(2, ("CLASSIFIER_UNAVAILABLE",))

    move_case(session, dispute, S.TRIAGED, actor_type=ActorType.RULES, actor_id=RULES,
              rationale="Classified and checked by the rules")  # fmt: skip
    _set_tier(session, dispute, decision, signals)
    if decision.tier == 1:
        move_case(session, dispute, S.INVESTIGATING, actor_type=ActorType.AGENT,
                  actor_id=RESOLVER, rationale="Tier 1: checking bank records")  # fmt: skip
    elif decision.tier >= 2:
        _to_human(session, dispute, "Tier needs a human decision")
    session.commit()
    return resume_case(session, case_id, deps)


def resume_case(session: Session, case_id: str, deps: Deps) -> DisputeState:
    """Finish whatever automatic step a case is waiting for. Safe to call any number of times."""
    dispute = _load(session, case_id)
    credit = _pipeline_credit(session, dispute)
    if credit is not None and dispute.state in (S.TRIAGED, S.DECISION_PENDING):
        return _request(session, dispute, deps, credit.credit_type, credit.requested_by_type)
    if not _pipeline_triaged(session, dispute):
        return dispute.state  # triaged elsewhere (e.g. seed data or a human): not ours to move
    if dispute.state is S.TRIAGED and dispute.tier == 0:
        return _request(session, dispute, deps, CreditType.INSTANT, ActorType.RULES)
    if dispute.state is S.INVESTIGATING and dispute.tier == 1:
        return _investigate(session, dispute, deps)
    return dispute.state


def cases_needing_work(session: Session, limit: int) -> list[str]:
    """New cases first (oldest first), then cases left half way."""
    new = session.scalars(
        select(Dispute.case_id).where(Dispute.state == S.SUBMITTED)
        .order_by(Dispute.created_at, Dispute.id).limit(limit)
    ).all()  # fmt: skip
    triaged_here = select(AuditEvent.case_id).where(AuditEvent.action == "TIER_DECIDED")
    stuck = session.scalars(
        select(Dispute.case_id)
        .where(
            (
                (
                    ((Dispute.state == S.TRIAGED) & (Dispute.tier == 0))
                    | ((Dispute.state == S.INVESTIGATING) & (Dispute.tier == 1))
                )
                & Dispute.case_id.in_(triaged_here)
            )
            | (
                Dispute.state.in_((S.TRIAGED, S.DECISION_PENDING))
                & Dispute.id.in_(
                    select(Credit.dispute_id).where(Credit.requested_by_type.in_(_PIPELINE_ACTORS))
                )
            )
        )
        .order_by(Dispute.id)
        .limit(limit)
    ).all()
    return list(dict.fromkeys([*new, *stuck]))[:limit]


# --- steps --------------------------------------------------------------------


def _switch_off(session: Session, dispute: Dispute, deps: Deps) -> DisputeState:
    decision = triage_tier(_facts(session, dispute, deps, frozenset()), deps.tiers)
    if decision.tier < 2:
        decision = TierDecision(2, ("AUTO_RESOLUTION_OFF",))
    move_case(session, dispute, S.TRIAGED, actor_type=ActorType.RULES, actor_id=RULES,
              rationale="Automatic resolution is switched off")  # fmt: skip
    _set_tier(session, dispute, decision, frozenset())
    _to_human(session, dispute, "Automatic resolution is switched off")
    session.commit()
    return dispute.state


def _classify(session: Session, dispute: Dispute, deps: Deps) -> Classification | None:
    """Ask the model for a label. Any failure means no label (the case then goes to a human)."""
    txn = dispute.transaction
    facts = {
        "date": txn.txn_date.isoformat(),
        "amount_inr": dispute.disputed_amount_paise / 100,
        "instrument": txn.instrument.type.value,
        "merchant": txn.merchant.name,
        "status": txn.status.value,
        "refund_status": txn.refund_status.value,
    }  # the member's chosen reason is left out on purpose: the label must be independent
    if txn.instrument.type.value != "UPI":
        facts["card_last4"] = txn.instrument.masked_id[-4:]
    try:
        result = deps.classify(facts, dispute.customer_description or "")
    except UsageLimitError:
        raise  # plan limit: leave the case SUBMITTED; the worker pauses and tries again later
    except Exception as exc:  # noqa: BLE001 - any model failure must route to a human
        _event(session, dispute, ActorType.AGENT, CLASSIFIER, "CLASSIFICATION_FAILED",
               outputs={"error": f"{type(exc).__name__}: {str(exc)[:200]}"},
               rationale="The classifier did not answer; a human will review")  # fmt: skip
        session.commit()
        return None
    _event(session, dispute, ActorType.AGENT, CLASSIFIER, "CASE_CLASSIFIED",
           inputs={"transaction": facts, "prompt_version": result.prompt_version},
           outputs=result.to_dict(), rationale=result.reason)  # fmt: skip
    session.commit()
    return result


def _investigate(session: Session, dispute: Dispute, deps: Deps) -> DisputeState:
    txn = dispute.transaction
    try:
        view = fetch_ledger_view(deps.mocks, txn.instrument.type, dispute.member_id, txn.id)
        evidence = assess(dispute.reason_code, view, _other_disputed_txns(session, dispute))
    except httpx.HTTPError:
        return dispute.state  # bank systems unreachable: stay INVESTIGATING, the worker retries
    _event(session, dispute, ActorType.AGENT, RESOLVER, "EVIDENCE_CHECKED",
           inputs={"reason_code": dispute.reason_code.value},
           outputs={"complete": evidence.complete, "findings": list(evidence.findings)},
           rationale="Checked bank records for the member's claim")  # fmt: skip

    rec = _recommendation(session, dispute, evidence)
    decision = agent_may_resolve(
        dispute.disputed_amount_paise, dispute.reason_code, rec,
        triage_facts(session, dispute, deps.today).merchant_disputes_today, deps.tiers,
    )  # fmt: skip
    move_case(session, dispute, S.DECISION_PENDING, actor_type=ActorType.AGENT, actor_id=RESOLVER,
              rationale="Investigation finished")  # fmt: skip
    if decision.tier != 1:
        _set_tier(session, dispute, decision, frozenset())
        _event(session, dispute, ActorType.RULES, RULES, "ROUTED_TO_HUMAN",
               outputs={"tier": decision.tier, "reasons": list(decision.reasons)},
               rationale="The agent may not resolve this case")  # fmt: skip
        session.commit()
        return dispute.state
    _event(session, dispute, ActorType.AGENT, RESOLVER, "AGENT_RECOMMENDED_APPROVE",
           outputs=_rec_dict(rec), rationale="Bank records back the member's claim")  # fmt: skip
    session.commit()
    return _request(session, dispute, deps, CreditType.DISPUTE_APPROVED, ActorType.AGENT, rec)


def _recommendation(session: Session, dispute: Dispute, evidence: Evidence) -> AgentRecommendation:
    """The agent only ever recommends approval (agents never decline). Without complete evidence
    the rules send the case to a human (EVIDENCE_INCOMPLETE). Confidence is the classifier's."""
    confidence = _classifier_confidence(session, dispute.case_id)
    return AgentRecommendation(AgentOutcome.APPROVE, confidence, evidence.complete)


def _request(
    session: Session,
    dispute: Dispute,
    deps: Deps,
    credit_type: CreditType,
    actor: ActorType,
    rec: AgentRecommendation | None = None,
) -> DisputeState:
    if actor is ActorType.AGENT and rec is None:
        rec = _recommendation_from_audit(session, dispute)
    body: dict[str, Any] = {
        "case_id": dispute.case_id,
        "credit_type": credit_type.value,
        "amount_paise": dispute.disputed_amount_paise,
        "requested_by_type": actor.value,
        "requested_by": RESOLVER if actor is ActorType.AGENT else RULES,
    }
    if rec is not None:
        body["recommendation"] = _rec_dict(rec)
    try:
        result = deps.payments.request_credit(body)
    except httpx.HTTPError:
        return dispute.state  # payments down: the worker retries later
    session.expire_all()  # payments wrote in its own session
    dispute = _load(session, dispute.case_id)
    if result["outcome"] == "POSTED":
        move_case(session, dispute, S.APPROVED, actor_type=actor, actor_id=body["requested_by"],
                  rationale="Credit posted by payments",
                  details={"ledger_reference": result["ledger_reference"]})  # fmt: skip
    elif result["outcome"] == "REFUSED":
        if dispute.state is S.TRIAGED:
            _to_human(session, dispute, "Payments refused the credit")
        refused = TierDecision(max(dispute.tier or 0, 2), tuple(result["reasons"]))
        _set_tier(session, dispute, refused, frozenset())
    session.commit()  # PENDING: the ledger has not confirmed; resume_case finishes it later
    return dispute.state


# --- helpers ------------------------------------------------------------------


def _load(session: Session, case_id: str) -> Dispute:
    dispute = session.scalar(
        select(Dispute)
        .where(Dispute.case_id == case_id)
        .options(
            joinedload(Dispute.transaction).options(
                joinedload(Transaction.instrument), joinedload(Transaction.merchant)
            )
        )
    )
    if dispute is None:
        raise LookupError(f"case {case_id} not found")
    return dispute


def _facts(
    session: Session, dispute: Dispute, deps: Deps, signals: frozenset[Signal]
) -> TriageFacts:
    return replace(triage_facts(session, dispute, deps.today), signals=signals)


def _set_tier(
    session: Session, dispute: Dispute, decision: TierDecision, signals: frozenset[Signal]
) -> None:
    dispute.tier = decision.tier
    _event(session, dispute, ActorType.RULES, RULES, "TIER_DECIDED",
           inputs={"signals": sorted(s.value for s in signals)},
           outputs={"tier": decision.tier, "reasons": list(decision.reasons)})  # fmt: skip


def _to_human(session: Session, dispute: Dispute, why: str) -> None:
    move_case(session, dispute, S.DECISION_PENDING, actor_type=ActorType.RULES, actor_id=RULES,
              rationale=why)  # fmt: skip


def _pipeline_credit(session: Session, dispute: Dispute) -> Credit | None:
    """A credit this pipeline asked for (never one a human started: humans finish their own)."""
    return session.scalar(
        select(Credit).where(
            Credit.dispute_id == dispute.id, Credit.requested_by_type.in_(_PIPELINE_ACTORS)
        )
    )


def _pipeline_triaged(session: Session, dispute: Dispute) -> bool:
    """True if this pipeline triaged the case (it always records TIER_DECIDED)."""
    return (
        session.scalar(
            select(AuditEvent.id)
            .where(AuditEvent.case_id == dispute.case_id, AuditEvent.action == "TIER_DECIDED")
            .limit(1)
        )
        is not None
    )


def _other_disputed_txns(session: Session, dispute: Dispute) -> set[int]:
    rows = session.scalars(
        select(Dispute.transaction_id).where(
            Dispute.member_id == dispute.member_id,
            Dispute.id != dispute.id,
            Dispute.state != S.WITHDRAWN,
        )
    )
    return set(rows)


def _classifier_confidence(session: Session, case_id: str) -> float:
    outputs = session.scalar(
        select(AuditEvent.outputs)
        .where(AuditEvent.case_id == case_id, AuditEvent.action == "CASE_CLASSIFIED")
        .order_by(AuditEvent.id.desc())
    )
    return float(outputs["confidence"]) if outputs else 0.0


def _recommendation_from_audit(session: Session, dispute: Dispute) -> AgentRecommendation:
    outputs = session.scalar(
        select(AuditEvent.outputs)
        .where(
            AuditEvent.case_id == dispute.case_id,
            AuditEvent.action == "AGENT_RECOMMENDED_APPROVE",
        )
        .order_by(AuditEvent.id.desc())
    )
    if not outputs:
        return AgentRecommendation(AgentOutcome.DECLINE, 0.0, False)
    return AgentRecommendation(
        AgentOutcome(outputs["outcome"]), float(outputs["confidence"]),
        bool(outputs["evidence_complete"]),
    )  # fmt: skip


def _rec_dict(rec: AgentRecommendation) -> dict[str, Any]:
    return {
        "outcome": rec.outcome.value,
        "confidence": rec.confidence,
        "evidence_complete": rec.evidence_complete,
        "signals": sorted(s.value for s in rec.signals),
    }


def _event(
    session: Session,
    dispute: Dispute,
    actor_type: ActorType,
    actor_id: str,
    action: str,
    *,
    inputs: dict[str, Any] | None = None,
    outputs: dict[str, Any] | None = None,
    rationale: str | None = None,
) -> None:
    record_event(session, case_id=dispute.case_id, actor_type=actor_type, actor_id=actor_id,
                 action=action, inputs=inputs, outputs=outputs, rationale=rationale)  # fmt: skip
