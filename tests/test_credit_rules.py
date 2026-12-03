"""Credit rules (pure): who may ask for which credit, and the re-checks before money moves.

Thresholds come from tiers.yaml, the same file production uses.
"""

from dataclasses import replace
from datetime import date

import pytest

from services.api.enums import ActorType, CreditType, DisputeState, ReasonCode
from services.rules.config_loader import tier_config
from services.rules.credits import CreditFacts, approvals_needed, credit_blockers
from services.rules.tiering import (
    AgentOutcome,
    AgentRecommendation,
    AutoCredit,
    Signal,
    TriageFacts,
)

CFG = tier_config()
TODAY = date(2026, 11, 6)
RUPEE = 100
BUDGET = CFG.tier0.daily_budget_paise
T0_MAX = CFG.tier0.max_amount_paise
T1_MAX = CFG.tier1.max_amount_paise
T2_MAX = CFG.tier2.max_amount_paise
MIN_CONF = CFG.tier1.min_confidence
GUARD = CFG.merchant_guard.max_disputes_per_day

TRIAGE = TriageFacts(
    today=TODAY,
    amount_paise=99 * RUPEE,
    reason_code=ReasonCode.FAILED_TXN,
    merchant_id=7,
    account_opened_on=date(2025, 1, 1),
    member_fraud_flag=False,
)

INSTANT = CreditFacts(
    credit_type=CreditType.INSTANT,
    requested_by_type=ActorType.RULES,
    amount_paise=99 * RUPEE,
    case_state=DisputeState.TRIAGED,
    case_tier=0,
    reason_code=ReasonCode.FAILED_TXN,
    disputed_amount_paise=99 * RUPEE,
    already_credited_paise=0,
    triage=TRIAGE,
)

APPROVE = AgentRecommendation(AgentOutcome.APPROVE, confidence=0.95, evidence_complete=True)

AGENT = CreditFacts(
    credit_type=CreditType.DISPUTE_APPROVED,
    requested_by_type=ActorType.AGENT,
    amount_paise=2_000 * RUPEE,
    case_state=DisputeState.DECISION_PENDING,
    case_tier=1,
    reason_code=ReasonCode.NOT_RECEIVED,
    disputed_amount_paise=2_000 * RUPEE,
    already_credited_paise=0,
    triage=replace(TRIAGE, amount_paise=2_000 * RUPEE),
    recommendation=APPROVE,
)

HUMAN = replace(
    AGENT,
    requested_by_type=ActorType.HUMAN,
    case_tier=2,
    amount_paise=30_000 * RUPEE,
    disputed_amount_paise=30_000 * RUPEE,
    recommendation=None,
    approvers=("analyst:a.rao",),
)


def blocked(base: CreditFacts, **changes: object) -> tuple[str, ...]:
    return credit_blockers(replace(base, **changes), CFG)


def triage(**changes: object) -> TriageFacts:
    return replace(TRIAGE, **changes)


# --- the happy paths ----------------------------------------------------------


@pytest.mark.parametrize("facts", [INSTANT, AGENT, HUMAN], ids=["instant", "agent", "human"])
def test_valid_requests_pass(facts: CreditFacts) -> None:
    assert credit_blockers(facts, CFG) == ()


# --- amount cap (every credit type) -------------------------------------------


def test_credit_up_to_the_disputed_amount_passes() -> None:
    assert blocked(HUMAN, already_credited_paise=10_000 * RUPEE, amount_paise=20_000 * RUPEE) == ()


def test_credit_one_paisa_over_the_disputed_amount_is_refused() -> None:
    reasons = blocked(HUMAN, already_credited_paise=10_000 * RUPEE, amount_paise=20_000 * RUPEE + 1)
    assert reasons == ("CREDIT_EXCEEDS_DISPUTED_AMOUNT",)


def test_zero_amount_is_refused() -> None:
    assert "AMOUNT_NOT_POSITIVE" in blocked(HUMAN, amount_paise=0)


# --- instant credit (Tier 0) --------------------------------------------------


@pytest.mark.parametrize("actor", [ActorType.AGENT, ActorType.HUMAN, ActorType.MEMBER])
def test_only_the_rules_may_ask_for_an_instant_credit(actor: ActorType) -> None:
    assert "INSTANT_CREDIT_RULES_ONLY" in blocked(INSTANT, requested_by_type=actor)


@pytest.mark.parametrize("tier", [None, 1, 2, 3])
def test_instant_credit_needs_a_tier0_case(tier: int | None) -> None:
    assert "CASE_NOT_TIER0" in blocked(INSTANT, case_tier=tier)


@pytest.mark.parametrize(
    "state",
    [DisputeState.SUBMITTED, DisputeState.DECISION_PENDING, DisputeState.WITHDRAWN,
     DisputeState.APPROVED, DisputeState.CLOSED],
)  # fmt: skip
def test_instant_credit_needs_a_triaged_case(state: DisputeState) -> None:
    assert f"CASE_STATE_{state.value}" in blocked(INSTANT, case_state=state)


def test_instant_amount_must_be_the_amount_the_rules_checked() -> None:
    assert "INSTANT_AMOUNT_MISMATCH" in blocked(INSTANT, amount_paise=50 * RUPEE)


def test_instant_at_the_tier0_limit_passes_and_one_paisa_over_is_refused() -> None:
    at = replace(INSTANT, amount_paise=T0_MAX, disputed_amount_paise=T0_MAX,
                 triage=triage(amount_paise=T0_MAX))  # fmt: skip
    over = replace(at, amount_paise=T0_MAX + 1, disputed_amount_paise=T0_MAX + 1,
                   triage=triage(amount_paise=T0_MAX + 1))  # fmt: skip
    assert credit_blockers(at, CFG) == ()
    assert "TIER0_AMOUNT_OVER_LIMIT" in credit_blockers(over, CFG)


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"account_opened_on": date(2026, 8, 9)}, "TIER0_ACCOUNT_TOO_NEW"),  # 89 days
        ({"member_fraud_flag": True}, "MEMBER_FRAUD_FLAG"),
        ({"prior_auto_credits": (AutoCredit(date(2026, 11, 1), 10 * RUPEE, 8),) * 2},
         "TIER0_TOO_MANY_AUTO_CREDITS_30D"),
        ({"prior_auto_credits": (AutoCredit(date(2026, 10, 1), 10 * RUPEE, 7),)},
         "TIER0_SAME_MERCHANT_RECENTLY_CREDITED"),
        ({"prior_auto_credits": (AutoCredit(date(2026, 3, 1), 450 * RUPEE, 8),)},
         "TIER0_AUTO_CREDIT_TOTAL_12M_OVER_LIMIT"),
        ({"auto_credit_used_today_paise": BUDGET - 98 * RUPEE}, "TIER0_DAILY_BUDGET_EXHAUSTED"),
        ({"merchant_disputes_today": GUARD + 1}, "MERCHANT_GUARD_PAUSED"),
    ],
)  # fmt: skip
def test_instant_credit_rechecks_every_tier0_rule_today(changes: dict, reason: str) -> None:
    assert reason in blocked(INSTANT, triage=triage(**changes))


def test_instant_credit_passes_when_budget_leaves_exactly_enough() -> None:
    assert blocked(INSTANT, triage=triage(auto_credit_used_today_paise=BUDGET - 99 * RUPEE)) == ()


def test_merchant_guard_at_the_limit_still_allows_instant_credit() -> None:
    assert blocked(INSTANT, triage=triage(merchant_disputes_today=GUARD)) == ()


# --- agent approval (Tier 1) --------------------------------------------------


def test_agent_needs_a_tier1_case() -> None:
    assert blocked(AGENT, case_tier=2) == ("CASE_NOT_TIER1",)


def test_agent_needs_a_recommendation() -> None:
    assert blocked(AGENT, recommendation=None) == ("AGENT_RECOMMENDATION_MISSING",)


def test_agent_cannot_credit_on_a_decline_recommendation() -> None:
    rec = replace(APPROVE, outcome=AgentOutcome.DECLINE)
    assert "AGENT_RECOMMENDS_DECLINE" in blocked(AGENT, recommendation=rec)


def test_agent_confidence_at_threshold_passes_just_below_is_refused() -> None:
    assert blocked(AGENT, recommendation=replace(APPROVE, confidence=MIN_CONF)) == ()
    below = replace(APPROVE, confidence=round(MIN_CONF - 0.0001, 4))
    assert "CONFIDENCE_BELOW_THRESHOLD" in blocked(AGENT, recommendation=below)


def test_agent_needs_complete_evidence() -> None:
    rec = replace(APPROVE, evidence_complete=False)
    assert "EVIDENCE_INCOMPLETE" in blocked(AGENT, recommendation=rec)


def test_agent_amount_at_tier1_limit_passes_one_paisa_over_is_refused() -> None:
    at = replace(AGENT, amount_paise=T1_MAX, disputed_amount_paise=T1_MAX + 1)
    assert credit_blockers(at, CFG) == ()
    over = replace(at, amount_paise=T1_MAX + 1)
    assert "AMOUNT_ABOVE_TIER1_LIMIT" in credit_blockers(over, CFG)


def test_agent_refused_while_merchant_is_paused() -> None:
    assert "MERCHANT_GUARD_PAUSED" in blocked(
        AGENT, triage=triage(merchant_disputes_today=GUARD + 1)
    )


@pytest.mark.parametrize("signal", list(Signal))
def test_agent_refused_on_any_risk_signal(signal: Signal) -> None:
    rec = replace(APPROVE, signals=frozenset({signal}))
    assert signal.value in blocked(AGENT, recommendation=rec)


def test_agent_approval_needs_decision_pending() -> None:
    assert "CASE_STATE_INVESTIGATING" in blocked(AGENT, case_state=DisputeState.INVESTIGATING)


# --- human approval (Tier 2 and maker-checker) --------------------------------


def test_human_approval_needs_a_named_approver() -> None:
    assert blocked(HUMAN, approvers=()) == ("APPROVER_REQUIRED",)
    assert blocked(HUMAN, approvers=("  ",)) == ("APPROVER_REQUIRED",)


def test_tier3_case_needs_two_different_humans() -> None:
    t3 = replace(HUMAN, case_tier=3)
    assert credit_blockers(t3, CFG) == ("SECOND_APPROVER_REQUIRED",)
    assert blocked(t3, approvers=("analyst:a.rao", "analyst:a.rao")) == (
        "SECOND_APPROVER_REQUIRED",
    )
    assert blocked(t3, approvers=("analyst:a.rao", "analyst:k.iyer")) == ()


def test_amount_above_tier2_limit_needs_two_humans_even_on_a_lower_tier_case() -> None:
    at = replace(HUMAN, amount_paise=T2_MAX, disputed_amount_paise=T2_MAX + 1)
    assert credit_blockers(at, CFG) == ()
    over = replace(at, amount_paise=T2_MAX + 1)
    assert credit_blockers(over, CFG) == ("SECOND_APPROVER_REQUIRED",)
    assert blocked(over, approvers=("analyst:a.rao", "analyst:k.iyer")) == ()


def test_approvals_needed() -> None:
    assert approvals_needed(2, T2_MAX, CFG) == 1
    assert approvals_needed(2, T2_MAX + 1, CFG) == 2
    assert approvals_needed(3, 100, CFG) == 2


@pytest.mark.parametrize("actor", [ActorType.RULES, ActorType.MEMBER, ActorType.SYSTEM])
def test_approval_credit_needs_agent_or_human(actor: ActorType) -> None:
    assert "APPROVAL_NEEDS_AGENT_OR_HUMAN" in blocked(HUMAN, requested_by_type=actor)


def test_human_approval_needs_decision_pending() -> None:
    assert "CASE_STATE_WITHDRAWN" in blocked(HUMAN, case_state=DisputeState.WITHDRAWN)


def test_tat_compensation_is_not_enabled_yet() -> None:
    assert "CREDIT_TYPE_NOT_ENABLED" in blocked(HUMAN, credit_type=CreditType.TAT_COMPENSATION)
