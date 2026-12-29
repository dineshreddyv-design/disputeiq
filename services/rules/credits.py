"""May this credit be posted? Pure functions: no I/O, all thresholds from tiers.yaml (passed in).

services/payments gathers the facts from the database and calls `credit_blockers`. An empty result
means the credit may be posted; otherwise every reason is returned for the audit log.

Who may ask for which credit:
- INSTANT (Tier 0): only the rules, on a case triaged to Tier 0 and still in TRIAGED. Every Tier 0
  check is run again on today's numbers (velocity, daily budget, merchant guard...).
- DISPUTE_APPROVED by the agent (Tier 1): only on a Tier 1 case in DECISION_PENDING, and only if
  `agent_may_resolve` still says Tier 1 (approve, confidence, evidence, amount, merchant guard).
- DISPUTE_APPROVED by humans: on a case in DECISION_PENDING. One named analyst, or two different
  ones (maker-checker) for a Tier 3 case or an amount above the Tier 2 limit.
- TAT_COMPENSATION (late cases): on an approved case only, for exactly the amount the rules
  work out. The hourly job (SYSTEM) up to the per-case limit; above it, a named analyst. Once per
  payment.
Refund credits never add up to more than the disputed amount. Compensation is on top of the refund
and has its own limits (compensation.yaml).
"""

from dataclasses import dataclass, field

from services.api.enums import ActorType, CreditType, DisputeState, ReasonCode
from services.rules.config_loader import CompensationConfig, TierConfig
from services.rules.tiering import (
    AgentRecommendation,
    TriageFacts,
    agent_may_resolve,
    triage_tier,
)

TIER0, TIER1, TIER3 = 0, 1, 3


@dataclass(frozen=True)
class CreditFacts:
    credit_type: CreditType
    requested_by_type: ActorType
    amount_paise: int  # this credit
    case_state: DisputeState
    case_tier: int | None
    reason_code: ReasonCode
    disputed_amount_paise: int
    already_credited_paise: int  # refunds posted or pending on this payment, no compensation
    triage: TriageFacts  # fresh facts for the Tier 0 re-check and the merchant guard
    recommendation: AgentRecommendation | None = None  # agent requests only
    approvers: tuple[str, ...] = field(default_factory=tuple)  # human requests only
    compensation_due_paise: int = 0  # worked out by payments, never by the caller
    compensation_already_given: bool = False  # on another case about the same payment


def approvals_needed(case_tier: int | None, amount_paise: int, config: TierConfig) -> int:
    """Two different humans for Tier 3 or above the Tier 2 limit (maker-checker), else one."""
    if case_tier == TIER3 or amount_paise > config.tier2.max_amount_paise:
        return 2
    return 1


def credit_blockers(
    f: CreditFacts, config: TierConfig, compensation: CompensationConfig | None = None
) -> tuple[str, ...]:
    """Every reason this credit may not be posted. Empty means it may."""
    if f.credit_type is CreditType.TAT_COMPENSATION:
        return tuple(_compensation_blockers(f, config, compensation))
    reasons = list(_amount_blockers(f))
    if f.credit_type is CreditType.INSTANT:
        reasons += _instant_blockers(f, config)
    elif f.credit_type is CreditType.DISPUTE_APPROVED:
        reasons += _approval_blockers(f, config)
    else:
        reasons.append("CREDIT_TYPE_NOT_ENABLED")
    return tuple(reasons)


def _compensation_blockers(
    f: CreditFacts, config: TierConfig, compensation: CompensationConfig | None
) -> list[str]:
    if compensation is None:
        return ["CREDIT_TYPE_NOT_ENABLED"]
    reasons: list[str] = []
    if f.reason_code not in compensation.reason_codes:
        reasons.append("COMPENSATION_REASON_NOT_COVERED")
    if f.case_state not in (DisputeState.APPROVED, DisputeState.CLOSED):
        reasons.append(f"CASE_STATE_{f.case_state.value}")
    if f.compensation_due_paise <= 0:
        reasons.append("COMPENSATION_NOT_DUE")
    elif f.amount_paise != f.compensation_due_paise:
        reasons.append("COMPENSATION_AMOUNT_MISMATCH")
    if f.compensation_already_given:
        reasons.append("COMPENSATION_ALREADY_GIVEN")
    if f.requested_by_type is ActorType.SYSTEM:
        if f.amount_paise > compensation.max_auto_per_case_paise:
            reasons.append("COMPENSATION_NEEDS_ANALYST")
    elif f.requested_by_type is ActorType.HUMAN:
        needed = approvals_needed(None, f.amount_paise, config)
        reasons += _missing_approvers(f, needed)
    else:
        reasons.append("COMPENSATION_REQUESTER_NOT_ALLOWED")
    return reasons


def _amount_blockers(f: CreditFacts) -> list[str]:
    if f.amount_paise <= 0:
        return ["AMOUNT_NOT_POSITIVE"]
    if f.already_credited_paise + f.amount_paise > f.disputed_amount_paise:
        return ["CREDIT_EXCEEDS_DISPUTED_AMOUNT"]
    return []


def _instant_blockers(f: CreditFacts, config: TierConfig) -> list[str]:
    reasons: list[str] = []
    if f.requested_by_type is not ActorType.RULES:
        reasons.append("INSTANT_CREDIT_RULES_ONLY")
    if f.case_tier != TIER0:
        reasons.append("CASE_NOT_TIER0")
    if f.case_state is not DisputeState.TRIAGED:
        reasons.append(f"CASE_STATE_{f.case_state.value}")
    if f.amount_paise != f.triage.amount_paise:
        reasons.append("INSTANT_AMOUNT_MISMATCH")  # the rules checked a different amount
    decision = triage_tier(f.triage, config)
    if decision.tier != TIER0:
        reasons += decision.reasons
    return reasons


def _approval_blockers(f: CreditFacts, config: TierConfig) -> list[str]:
    reasons: list[str] = []
    if f.case_state is not DisputeState.DECISION_PENDING:
        reasons.append(f"CASE_STATE_{f.case_state.value}")
    if f.requested_by_type is ActorType.AGENT:
        reasons += _agent_blockers(f, config)
    elif f.requested_by_type is ActorType.HUMAN:
        reasons += _human_blockers(f, config)
    else:
        reasons.append("APPROVAL_NEEDS_AGENT_OR_HUMAN")
    return reasons


def _agent_blockers(f: CreditFacts, config: TierConfig) -> list[str]:
    if f.case_tier != TIER1:
        return ["CASE_NOT_TIER1"]
    if f.recommendation is None:
        return ["AGENT_RECOMMENDATION_MISSING"]
    decision = agent_may_resolve(
        f.amount_paise,
        f.reason_code,
        f.recommendation,
        f.triage.merchant_disputes_today,
        config,
    )
    return [] if decision.tier == TIER1 else list(decision.reasons)


def _human_blockers(f: CreditFacts, config: TierConfig) -> list[str]:
    return _missing_approvers(f, approvals_needed(f.case_tier, f.amount_paise, config))


def _missing_approvers(f: CreditFacts, needed: int) -> list[str]:
    distinct = {a.strip() for a in f.approvers if a.strip()}
    if len(distinct) >= needed:
        return []
    return ["SECOND_APPROVER_REQUIRED" if needed == 2 else "APPROVER_REQUIRED"]
