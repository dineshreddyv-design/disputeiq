import type { CaseState, CaseSummary, InstrumentType, ReasonCode } from "@/lib/api";

/** Plain-language reasons for the 5 MVP reason codes, as the member sees them. */
export const REASONS: Record<ReasonCode, { label: string; hint: string }> = {
  FAILED_TXN: {
    label: "Payment failed but money was taken",
    hint: "The payment showed as failed or timed out, but my account was debited.",
  },
  CREDIT_NOT_PROCESSED: {
    label: "Refund not received",
    hint: "I cancelled or returned it and the merchant agreed to refund, but it hasn't arrived.",
  },
  NOT_RECEIVED: {
    label: "Didn't receive what I paid for",
    hint: "The goods or service never arrived.",
  },
  DUPLICATE_OR_WRONG_AMOUNT: {
    label: "Charged twice or the wrong amount",
    hint: "The same payment went through twice, or I was charged more than agreed.",
  },
  RECURRING_AFTER_CANCEL: {
    label: "Charged after I cancelled",
    hint: "A subscription or auto-pay charged me after I had cancelled it.",
  },
};

/** What each case state means to the member (timeline wording). */
export const STATE_TEXT: Record<CaseState, string> = {
  SUBMITTED: "Dispute received",
  TRIAGED: "Checked against your account",
  INVESTIGATING: "We're looking into it",
  AWAITING_MERCHANT: "Waiting for the merchant to reply",
  AWAITING_NETWORK: "Waiting for the card network",
  AWAITING_CUSTOMER: "We need more information from you",
  DECISION_PENDING: "A specialist is reviewing your case",
  APPROVED: "Approved",
  DECLINED: "Declined",
  CLOSED: "Closed",
  WITHDRAWN: "You withdrew this dispute",
  REOPENED: "Reopened",
};

export type ChipTone = "progress" | "action" | "success" | "danger" | "neutral";

export function statusChip(state: CaseState): { text: string; tone: ChipTone } {
  switch (state) {
    case "APPROVED":
      return { text: "Approved", tone: "success" };
    case "DECLINED":
      return { text: "Declined", tone: "danger" };
    case "CLOSED":
      return { text: "Closed", tone: "neutral" };
    case "WITHDRAWN":
      return { text: "Withdrawn", tone: "neutral" };
    case "AWAITING_CUSTOMER":
      return { text: "Action needed", tone: "action" };
    default:
      return { text: "In progress", tone: "progress" };
  }
}

/** States the automatic pipeline moves through within seconds: the screen checks often. */
const MOVING_SOON: ReadonlySet<CaseState> = new Set(["SUBMITTED", "TRIAGED", "INVESTIGATING"]);

/** How often the case screen re-checks the case, or null to stop. */
export function refreshEveryMs(c: CaseSummary): number | null {
  if (MOVING_SOON.has(c.state)) return 2_000;
  return c.is_open ? 15_000 : null;
}

const SHORT_INSTRUMENT: Record<InstrumentType, string> = {
  CREDIT_CARD: "Credit card",
  DEBIT_CARD: "Debit card",
  UPI: "UPI",
};

/** "Credit card ••8812" or "UPI". Only the last 4 digits ever reach the screen. */
export function instrumentName(type: InstrumentType, maskedId: string): string {
  return type === "UPI" ? "UPI" : `${SHORT_INSTRUMENT[type]} ${maskedId}`;
}
