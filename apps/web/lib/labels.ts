import type { CaseState } from "@/lib/api";

/** Workbench wording (staff-facing; the customer app uses lib/disputes.ts). */
export const STATE_LABEL: Record<CaseState, string> = {
  SUBMITTED: "Submitted",
  TRIAGED: "Triaged",
  INVESTIGATING: "Investigating",
  AWAITING_MERCHANT: "Awaiting merchant",
  AWAITING_NETWORK: "Awaiting network",
  AWAITING_CUSTOMER: "Awaiting customer",
  DECISION_PENDING: "Needs decision",
  APPROVED: "Approved",
  DECLINED: "Declined",
  CLOSED: "Closed",
  WITHDRAWN: "Withdrawn",
  REOPENED: "Reopened",
};

export const REASON_SHORT: Record<string, string> = {
  FAILED_TXN: "Failed transaction",
  CREDIT_NOT_PROCESSED: "Refund not processed",
  NOT_RECEIVED: "Not received",
  DUPLICATE_OR_WRONG_AMOUNT: "Duplicate / wrong amount",
  RECURRING_AFTER_CANCEL: "Recurring after cancel",
};

export const TIER_LABEL: Record<string, string> = {
  "0": "Tier 0 · instant credit",
  "1": "Tier 1 · agent resolves",
  "2": "Tier 2 · analyst",
  "3": "Tier 3 · two analysts",
  untiered: "Not tiered yet",
};

/** Rule and routing reason codes in plain words; unknown codes are shown as they are. */
const RULE_REASONS: Record<string, string> = {
  AMOUNT_ABOVE_TIER2_LIMIT: "Amount above the Tier 2 limit",
  AMOUNT_ABOVE_TIER1_LIMIT: "Amount above the Tier 1 limit",
  SUSPECTED_FRAUD: "Suspected fraud",
  REPEAT_DISPUTER: "Repeat disputer",
  CONFLICTING_EVIDENCE: "Classifier disagrees with the member's reason",
  MERCHANT_GUARD_PAUSED: "Merchant paused by the merchant guard",
  EVIDENCE_INCOMPLETE: "Bank records don't confirm the claim",
  CONFIDENCE_BELOW_THRESHOLD: "Model confidence below the threshold",
  CLASSIFIER_UNAVAILABLE: "Classifier did not answer",
  AUTO_RESOLUTION_OFF: "Automatic resolution switched off",
  SECOND_APPROVER_REQUIRED: "Needs a second analyst",
  MEMBER_FRAUD_FLAG: "Member has a fraud flag",
  REASON_NOT_IN_MVP: "Reason not handled automatically yet",
  AGENT_RECOMMENDS_DECLINE: "Agent would decline (only humans decline)",
  TIER0_ALL_CHECKS_PASSED: "All instant-credit checks passed",
  TIER0_AMOUNT_OVER_LIMIT: "Too large for an instant credit",
  TIER0_TOO_MANY_AUTO_CREDITS_30D: "Too many instant credits in 30 days",
  TIER0_TOO_MANY_AUTO_CREDITS_12M: "Too many instant credits in 12 months",
  TIER0_AUTO_CREDIT_TOTAL_12M_OVER_LIMIT: "Instant-credit total for 12 months reached",
  TIER0_ACCOUNT_TOO_NEW: "Account too new for an instant credit",
  TIER0_FRAUD_FLAG: "Fraud flag blocks instant credit",
  TIER0_SAME_MERCHANT_RECENTLY_CREDITED: "Same merchant credited recently",
  TIER0_DAILY_BUDGET_EXHAUSTED: "Daily instant-credit budget used up",
  LEGAL_OR_MEDIA: "Legal or media mention",
  OMBUDSMAN: "Ombudsman involved",
  COMPLAINT: "Complaint",
  VULNERABILITY: "Vulnerable customer",
  COMPENSATION_DAILY_BUDGET_EXHAUSTED: "Daily compensation budget used up: tried again tomorrow",
  COMPENSATION_NEEDS_ANALYST: "Compensation above the automatic limit",
};

export function ruleReason(code: string): string {
  return RULE_REASONS[code] ?? code.replaceAll("_", " ").toLowerCase();
}

export const ACTOR_LABEL: Record<string, string> = {
  MEMBER: "Member",
  AGENT: "Agent",
  RULES: "Rules",
  HUMAN: "Analyst",
  SYSTEM: "System",
};
