"""Tier rules: every boundary from CLAUDE.md, thresholds read from tiers.yaml (same file as prod).

Each test starts from a case that qualifies for Tier 0 and changes one fact.
"""

from dataclasses import replace
from datetime import date, timedelta

import pytest

from services.api.enums import ReasonCode
from services.rules.config_loader import tier_config
from services.rules.tiering import (
    AgentOutcome,
    AgentRecommendation,
    AutoCredit,
    Signal,
    TriageFacts,
    agent_may_resolve,
    tier0_blockers,
    triage_tier,
)

CFG = tier_config()
TODAY = date(2026, 11, 6)
RUPEE = 100  # paise
MERCHANT, OTHER_MERCHANT = 7, 8

BASE = TriageFacts(
    today=TODAY,
    amount_paise=50 * RUPEE,
    reason_code=ReasonCode.FAILED_TXN,
    merchant_id=MERCHANT,
    account_opened_on=date(2025, 1, 1),
    member_fraud_flag=False,
)


def days_ago(n: int) -> date:
    return TODAY - timedelta(days=n)


def credit(n_days_ago: int, rupees: int = 10, merchant: int = OTHER_MERCHANT) -> AutoCredit:
    return AutoCredit(days_ago(n_days_ago), rupees * RUPEE, merchant)


def tier(**changes: object) -> int:
    return triage_tier(replace(BASE, **changes), CFG).tier


def blockers(**changes: object) -> tuple[str, ...]:
    return tier0_blockers(replace(BASE, **changes), CFG)


def test_config_matches_claude_md() -> None:
    t0, t1, t2 = CFG.tier0, CFG.tier1, CFG.tier2
    assert (t0.max_amount_inr, t1.max_amount_inr, t2.max_amount_inr) == (100, 25000, 50000)
    assert (t0.max_auto_credits_30d, t0.max_auto_credits_12m) == (2, 6)
    assert (t0.max_auto_credit_total_12m_inr, t0.min_account_age_days) == (500, 90)
    assert (t0.same_merchant_cooldown_days, t0.daily_budget_inr) == (90, 200000)
    assert (t1.min_confidence, CFG.merchant_guard.max_disputes_per_day) == (0.90, 20)


def test_base_case_is_tier0() -> None:
    decision = triage_tier(BASE, CFG)
    assert (decision.tier, decision.reasons) == (0, ("TIER0_ALL_CHECKS_PASSED",))


# --- amount boundaries --------------------------------------------------------


@pytest.mark.parametrize(
    ("paise", "expected"),
    [
        (100 * RUPEE, 0),  # ₹100.00
        (100 * RUPEE + 1, 1),  # ₹100.01
        (25000 * RUPEE, 1),  # ₹25,000.00
        (25000 * RUPEE + 1, 2),  # ₹25,000.01
        (50000 * RUPEE, 2),  # ₹50,000.00
        (50000 * RUPEE + 1, 3),  # ₹50,000.01
    ],
)
def test_amount_boundaries(paise: int, expected: int) -> None:
    assert tier(amount_paise=paise) == expected


def test_tier1_explains_why_not_tier0() -> None:
    d = triage_tier(replace(BASE, amount_paise=101 * RUPEE), CFG)
    assert (d.tier, d.reasons) == (1, ("TIER0_AMOUNT_OVER_LIMIT",))


# --- Tier 0 velocity limits ---------------------------------------------------


def test_one_auto_credit_in_30_days_still_tier0() -> None:
    assert tier(prior_auto_credits=(credit(5),)) == 0


def test_two_auto_credits_in_30_days_blocks() -> None:
    assert "TIER0_TOO_MANY_AUTO_CREDITS_30D" in blockers(prior_auto_credits=(credit(5), credit(29)))


def test_credit_exactly_30_days_ago_no_longer_counts() -> None:
    assert blockers(prior_auto_credits=(credit(5), credit(30))) == ()


def test_five_auto_credits_in_12_months_still_tier0() -> None:
    credits = tuple(credit(n) for n in (40, 100, 160, 220, 280))
    assert blockers(prior_auto_credits=credits) == ()


def test_six_auto_credits_in_12_months_blocks() -> None:
    credits = tuple(credit(n) for n in (40, 100, 160, 220, 280, 364))
    assert blockers(prior_auto_credits=credits) == ("TIER0_TOO_MANY_AUTO_CREDITS_12M",)


def test_credit_exactly_365_days_ago_no_longer_counts() -> None:
    credits = tuple(credit(n) for n in (40, 100, 160, 220, 280, 365))
    assert blockers(prior_auto_credits=credits) == ()


def test_12_month_total_of_exactly_500_is_allowed() -> None:
    # ₹400 earlier + ₹100 now = ₹500
    assert blockers(amount_paise=100 * RUPEE, prior_auto_credits=(credit(60, 400),)) == ()


def test_12_month_total_over_500_blocks() -> None:
    # ₹401 earlier + ₹100 now = ₹501
    assert blockers(amount_paise=100 * RUPEE, prior_auto_credits=(credit(60, 401),)) == (
        "TIER0_AUTO_CREDIT_TOTAL_12M_OVER_LIMIT",
    )


# --- other Tier 0 conditions --------------------------------------------------


@pytest.mark.parametrize(("age_days", "ok"), [(89, False), (90, True)])
def test_account_age(age_days: int, ok: bool) -> None:
    result = blockers(account_opened_on=days_ago(age_days))
    assert (result == ()) is ok
    if not ok:
        assert result == ("TIER0_ACCOUNT_TOO_NEW",)


@pytest.mark.parametrize(("n", "ok"), [(89, False), (90, True)])
def test_same_merchant_cooldown(n: int, ok: bool) -> None:
    result = blockers(prior_auto_credits=(credit(n, merchant=MERCHANT),))
    assert (result == ()) is ok
    if not ok:
        assert result == ("TIER0_SAME_MERCHANT_RECENTLY_CREDITED",)


def test_other_merchant_credit_does_not_trigger_cooldown() -> None:
    assert blockers(prior_auto_credits=(credit(10, merchant=OTHER_MERCHANT),)) == ()


@pytest.mark.parametrize(
    ("used_rupees", "ok"),
    [(199_950, True), (199_951, False)],  # + ₹50 now: exactly ₹2,00,000 is allowed
)
def test_daily_budget(used_rupees: int, ok: bool) -> None:
    result = blockers(auto_credit_used_today_paise=used_rupees * RUPEE)
    assert (result == ()) is ok
    if not ok:
        assert result == ("TIER0_DAILY_BUDGET_EXHAUSTED",)


def test_fraud_flag_is_tier3_and_blocks_tier0() -> None:
    d = triage_tier(replace(BASE, member_fraud_flag=True), CFG)
    assert (d.tier, d.reasons) == (3, ("MEMBER_FRAUD_FLAG",))
    assert "TIER0_FRAUD_FLAG" in blockers(member_fraud_flag=True)


def test_all_tier0_blockers_are_listed_together() -> None:
    result = blockers(
        amount_paise=101 * RUPEE,
        account_opened_on=days_ago(10),
        auto_credit_used_today_paise=200_000 * RUPEE,
    )
    assert result == (
        "TIER0_AMOUNT_OVER_LIMIT",
        "TIER0_ACCOUNT_TOO_NEW",
        "TIER0_DAILY_BUDGET_EXHAUSTED",
    )


# --- merchant guard -----------------------------------------------------------


@pytest.mark.parametrize(("count", "expected"), [(20, 0), (21, 2)])
def test_merchant_guard(count: int, expected: int) -> None:
    assert tier(merchant_disputes_today=count) == expected


# --- repeat disputer ----------------------------------------------------------


def test_two_recent_disputes_is_not_repeat() -> None:
    assert tier(prior_dispute_dates=(days_ago(5), days_ago(40))) == 0


def test_three_recent_disputes_is_repeat_tier3() -> None:
    d = triage_tier(
        replace(BASE, prior_dispute_dates=(days_ago(5), days_ago(40), days_ago(89))), CFG
    )
    assert (d.tier, d.reasons) == (3, ("REPEAT_DISPUTER",))


def test_old_disputes_do_not_count() -> None:
    assert tier(prior_dispute_dates=(days_ago(5), days_ago(40), days_ago(90))) == 0


# --- signals ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("signal", "expected"),
    [
        (Signal.SUSPECTED_FRAUD, 3),
        (Signal.LEGAL_OR_MEDIA, 3),
        (Signal.OMBUDSMAN, 3),
        (Signal.COMPLAINT, 2),
        (Signal.VULNERABILITY, 2),
        (Signal.CONFLICTING_EVIDENCE, 2),
    ],
)
def test_signals(signal: Signal, expected: int) -> None:
    assert tier(signals=frozenset({signal})) == expected


def test_tier3_wins_over_tier2() -> None:
    d = triage_tier(
        replace(
            BASE,
            amount_paise=30000 * RUPEE,
            signals=frozenset({Signal.COMPLAINT, Signal.OMBUDSMAN}),
        ),
        CFG,
    )
    assert (d.tier, d.reasons) == (3, ("OMBUDSMAN",))


# --- after the agent investigates ---------------------------------------------

GOOD = AgentRecommendation(AgentOutcome.APPROVE, confidence=0.95, evidence_complete=True)


def resolve(rec: AgentRecommendation = GOOD, amount_rupees: int = 5000, merchant_today: int = 1):
    return agent_may_resolve(
        amount_rupees * RUPEE, ReasonCode.NOT_RECEIVED, rec, merchant_today, CFG
    )


def test_agent_approval_within_limits_stands() -> None:
    assert resolve().tier == 1


@pytest.mark.parametrize(("confidence", "expected"), [(0.90, 1), (0.8999, 2)])
def test_confidence_threshold(confidence: float, expected: int) -> None:
    assert resolve(replace(GOOD, confidence=confidence)).tier == expected


def test_agent_never_declines() -> None:
    d = resolve(replace(GOOD, outcome=AgentOutcome.DECLINE, confidence=0.99))
    assert (d.tier, d.reasons) == (2, ("AGENT_RECOMMENDS_DECLINE",))


def test_incomplete_evidence_goes_to_human() -> None:
    assert resolve(replace(GOOD, evidence_complete=False)).reasons == ("EVIDENCE_INCOMPLETE",)


@pytest.mark.parametrize(("rupees", "expected"), [(25000, 1), (25001, 2)])
def test_agent_amount_limit(rupees: int, expected: int) -> None:
    assert resolve(amount_rupees=rupees).tier == expected


def test_paused_merchant_goes_to_human() -> None:
    assert resolve(merchant_today=21).reasons == ("MERCHANT_GUARD_PAUSED",)


@pytest.mark.parametrize(
    ("signal", "expected"),
    [(Signal.CONFLICTING_EVIDENCE, 2), (Signal.COMPLAINT, 2), (Signal.SUSPECTED_FRAUD, 3)],
)
def test_signals_found_during_investigation(signal: Signal, expected: int) -> None:
    assert resolve(replace(GOOD, signals=frozenset({signal}))).tier == expected
