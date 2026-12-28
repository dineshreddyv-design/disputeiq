"""Who decides a dispute? Pure functions: no I/O, all thresholds from tiers.yaml (passed in).

Two decisions:
1. `triage_tier`: at triage, the tier a new case starts in (0, 1, 2 or 3).
2. `agent_may_resolve`: after a Tier 1 investigation, may the agent's recommendation stand, or must
   the case go to a human (Tier 2)? Agents never decline: a decline always goes to a human.

Checks run from the top tier down, first match wins:
- Tier 3 (two humans): amount above the Tier 2 limit, suspected fraud or abuse, repeat disputer,
  legal or media, Ombudsman.
- Tier 2 (one human): amount above the Tier 1 limit, complaint, vulnerability, conflicting evidence,
  merchant paused by the merchant guard.
- Tier 0 (rules credit now): every Tier 0 check passes.
- Tier 1 (agent resolves): everything else.

Every decision carries reason codes, so the audit log shows exactly why a case got its tier.
"""

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum

from services.api.enums import ReasonCode
from services.rules.config_loader import TierConfig

DAYS_12M = 365


class Signal(StrEnum):
    """Risk signals found by triage or investigation (any one changes who decides)."""

    SUSPECTED_FRAUD = "SUSPECTED_FRAUD"
    LEGAL_OR_MEDIA = "LEGAL_OR_MEDIA"
    OMBUDSMAN = "OMBUDSMAN"
    COMPLAINT = "COMPLAINT"
    VULNERABILITY = "VULNERABILITY"
    CONFLICTING_EVIDENCE = "CONFLICTING_EVIDENCE"


TIER3_SIGNALS = frozenset({Signal.SUSPECTED_FRAUD, Signal.LEGAL_OR_MEDIA, Signal.OMBUDSMAN})
TIER2_SIGNALS = frozenset({Signal.COMPLAINT, Signal.VULNERABILITY, Signal.CONFLICTING_EVIDENCE})


@dataclass(frozen=True)
class AutoCredit:
    """An earlier Tier 0 instant credit to this member."""

    credited_on: date
    amount_paise: int
    merchant_id: int


@dataclass(frozen=True)
class TriageFacts:
    today: date
    amount_paise: int  # the disputed amount
    reason_code: ReasonCode
    merchant_id: int
    account_opened_on: date
    member_fraud_flag: bool
    prior_auto_credits: tuple[AutoCredit, ...] = ()
    prior_dispute_dates: tuple[date, ...] = ()  # this member's earlier disputes (not this one)
    merchant_disputes_today: int = 1  # disputes against this merchant today, including this one
    auto_credit_used_today_paise: int = 0  # Tier 0 credits already posted today, all members
    signals: frozenset[Signal] = field(default_factory=frozenset)


@dataclass(frozen=True)
class TierDecision:
    tier: int
    reasons: tuple[str, ...]  # why this tier (and, for Tier 1, why not Tier 0)


def _in_last(today: date, day: date, days: int) -> bool:
    return 0 <= (today - day).days < days


def merchant_paused(merchant_disputes_today: int, config: TierConfig) -> bool:
    return merchant_disputes_today > config.merchant_guard.max_disputes_per_day


def triage_tier(f: TriageFacts, config: TierConfig) -> TierDecision:
    tier3 = _tier3_reasons(f, config)
    if tier3:
        return TierDecision(3, tier3)
    tier2 = _tier2_reasons(f, config)
    if tier2:
        return TierDecision(2, tier2)
    blockers = tier0_blockers(f, config)
    if not blockers:
        return TierDecision(0, ("TIER0_ALL_CHECKS_PASSED",))
    return TierDecision(1, blockers)


def _tier3_reasons(f: TriageFacts, config: TierConfig) -> tuple[str, ...]:
    reasons: list[str] = []
    if f.amount_paise > config.tier2.max_amount_paise:
        reasons.append("AMOUNT_ABOVE_TIER2_LIMIT")
    if f.member_fraud_flag:
        reasons.append("MEMBER_FRAUD_FLAG")
    rd = config.repeat_disputer
    recent = sum(_in_last(f.today, d, rd.window_days) for d in f.prior_dispute_dates)
    if recent >= rd.min_prior_disputes:
        reasons.append("REPEAT_DISPUTER")
    reasons += sorted(s.value for s in f.signals & TIER3_SIGNALS)
    return tuple(reasons)


def _tier2_reasons(f: TriageFacts, config: TierConfig) -> tuple[str, ...]:
    reasons: list[str] = []
    if f.amount_paise > config.tier1.max_amount_paise:
        reasons.append("AMOUNT_ABOVE_TIER1_LIMIT")
    if merchant_paused(f.merchant_disputes_today, config):
        reasons.append("MERCHANT_GUARD_PAUSED")
    reasons += sorted(s.value for s in f.signals & TIER2_SIGNALS)
    return tuple(reasons)


def tier0_blockers(f: TriageFacts, config: TierConfig) -> tuple[str, ...]:
    """Every Tier 0 condition that fails. Empty means the case qualifies for instant credit."""
    c = config.tier0
    blockers: list[str] = []
    if f.amount_paise > c.max_amount_paise:
        blockers.append("TIER0_AMOUNT_OVER_LIMIT")
    last_30d = [a for a in f.prior_auto_credits if _in_last(f.today, a.credited_on, 30)]
    if len(last_30d) + 1 > c.max_auto_credits_30d:
        blockers.append("TIER0_TOO_MANY_AUTO_CREDITS_30D")
    last_12m = [a for a in f.prior_auto_credits if _in_last(f.today, a.credited_on, DAYS_12M)]
    if len(last_12m) + 1 > c.max_auto_credits_12m:
        blockers.append("TIER0_TOO_MANY_AUTO_CREDITS_12M")
    if sum(a.amount_paise for a in last_12m) + f.amount_paise > c.max_auto_credit_total_12m_paise:
        blockers.append("TIER0_AUTO_CREDIT_TOTAL_12M_OVER_LIMIT")
    if (f.today - f.account_opened_on).days < c.min_account_age_days:
        blockers.append("TIER0_ACCOUNT_TOO_NEW")
    if f.member_fraud_flag:
        blockers.append("TIER0_FRAUD_FLAG")
    if any(
        a.merchant_id == f.merchant_id
        and _in_last(f.today, a.credited_on, c.same_merchant_cooldown_days)
        for a in f.prior_auto_credits
    ):
        blockers.append("TIER0_SAME_MERCHANT_RECENTLY_CREDITED")
    if f.auto_credit_used_today_paise + f.amount_paise > c.daily_budget_paise:
        blockers.append("TIER0_DAILY_BUDGET_EXHAUSTED")
    return tuple(blockers)


# --- after the agent investigates ---------------------------------------------


class AgentOutcome(StrEnum):
    APPROVE = "APPROVE"
    DECLINE = "DECLINE"


@dataclass(frozen=True)
class AgentRecommendation:
    outcome: AgentOutcome
    confidence: float
    evidence_complete: bool
    signals: frozenset[Signal] = field(default_factory=frozenset)


MVP_REASON_CODES = frozenset(ReasonCode)


def agent_may_resolve(
    amount_paise: int,
    reason_code: ReasonCode,
    rec: AgentRecommendation,
    merchant_disputes_today: int,
    config: TierConfig,
) -> TierDecision:
    """Tier 1 if the agent's approval may stand; otherwise Tier 2 or 3 with the reasons."""
    tier3 = tuple(sorted(s.value for s in rec.signals & TIER3_SIGNALS))
    if tier3:
        return TierDecision(3, tier3)
    reasons: list[str] = []
    if rec.outcome is not AgentOutcome.APPROVE:
        reasons.append("AGENT_RECOMMENDS_DECLINE")  # agents never decline
    if rec.confidence < config.tier1.min_confidence:
        reasons.append("CONFIDENCE_BELOW_THRESHOLD")
    if not rec.evidence_complete:
        reasons.append("EVIDENCE_INCOMPLETE")
    if amount_paise > config.tier1.max_amount_paise:
        reasons.append("AMOUNT_ABOVE_TIER1_LIMIT")
    if reason_code not in MVP_REASON_CODES:
        reasons.append("REASON_NOT_IN_MVP")
    if merchant_paused(merchant_disputes_today, config):
        reasons.append("MERCHANT_GUARD_PAUSED")
    reasons += sorted(s.value for s in rec.signals & TIER2_SIGNALS)
    if reasons:
        return TierDecision(2, tuple(reasons))
    return TierDecision(1, ("AGENT_WITHIN_LIMITS",))
