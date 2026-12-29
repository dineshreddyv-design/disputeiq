import { currentMemberId } from "@/lib/staff";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type InstrumentType = "CREDIT_CARD" | "DEBIT_CARD" | "UPI";
export type EligibilityStatus =
  "ELIGIBLE" | "REFUNDED" | "DISPUTE_OPEN" | "TOO_OLD" | "NOT_SETTLED";

export interface Transaction {
  id: number;
  txn_date: string;
  amount_paise: number;
  currency: string;
  status: string;
  refund_status: string;
  refunded_on: string | null;
  rrn_or_utr: string;
  merchant: { id: number; name: string };
  instrument: { id: number; type: InstrumentType; label: string; masked_id: string };
  dispute_eligibility: {
    status: EligibilityStatus;
    refunded_on: string | null;
    case_id: string | null;
  };
}

export interface TransactionPage {
  member_id: number;
  items: Transaction[];
  next_cursor: string | null;
}

export interface TransactionQuery {
  instrument?: InstrumentType;
  q?: string;
  cursor?: string;
  limit?: number;
}

export async function fetchTransactions(
  query: TransactionQuery,
  signal?: AbortSignal,
): Promise<TransactionPage> {
  const params = new URLSearchParams();
  if (query.instrument) params.set("instrument", query.instrument);
  if (query.q) params.set("q", query.q);
  if (query.cursor) params.set("cursor", query.cursor);
  params.set("limit", String(query.limit ?? 20));
  const res = await fetch(`${API_URL}/members/${currentMemberId()}/transactions?${params}`, {
    signal,
    cache: "no-store",
  });
  if (!res.ok) throw new Error(`Could not load transactions (${res.status})`);
  return res.json();
}

// --- disputes (Sprint 2 step 5) ---------------------------------------------------

export type ReasonCode =
  | "FAILED_TXN"
  | "CREDIT_NOT_PROCESSED"
  | "NOT_RECEIVED"
  | "DUPLICATE_OR_WRONG_AMOUNT"
  | "RECURRING_AFTER_CANCEL";

export type CaseState =
  | "SUBMITTED"
  | "TRIAGED"
  | "INVESTIGATING"
  | "AWAITING_MERCHANT"
  | "AWAITING_NETWORK"
  | "AWAITING_CUSTOMER"
  | "DECISION_PENDING"
  | "APPROVED"
  | "DECLINED"
  | "CLOSED"
  | "WITHDRAWN"
  | "REOPENED";

export interface CaseSummary {
  case_id: string;
  state: CaseState;
  is_open: boolean;
  reason_code: ReasonCode;
  disputed_amount_paise: number;
  credited_amount_paise: number;
  tat_due_date: string;
  created_at: string;
  transaction: {
    id: number;
    txn_date: string;
    amount_paise: number;
    merchant_name: string;
    instrument_type: InstrumentType;
    instrument_label: string;
    instrument_masked_id: string;
  };
}

export interface CaseDetail extends CaseSummary {
  description: string | null;
  tier: number | null;
  can_withdraw: boolean;
  timeline: { state: CaseState; at: string; actor_type: string }[];
  credits: {
    credit_type: "INSTANT" | "DISPUTE_APPROVED" | "TAT_COMPENSATION";
    amount_paise: number;
    status: "PENDING" | "POSTED";
    posted_at: string | null;
  }[];
  attachments: { filename: string; content_type: string; size_bytes: number }[];
  /** The bank's question, while the case waits for the member. */
  info_request: { title: string; message: string; requested_at: string } | null;
  /** Why it was declined, in the member's words. */
  decline_reason: string | null;
  /** Still open after the resolve-by date. */
  overdue: boolean;
  /** Late-case compensation, on top of the refund. */
  compensation: {
    status: "ACCRUING" | "ON_ITS_WAY" | "PAID";
    late_days: number;
    amount_paise: number;
  } | null;
}

export interface DisputeFormRules {
  reason_codes: ReasonCode[];
  description_min_chars: number;
  description_max_chars: number;
  attachments: { max_files: number; max_bytes_per_file: number; allowed_types: string[] };
}

export interface NewDispute {
  transaction_id: number;
  reason_code: ReasonCode;
  description: string;
  idempotency_key: string;
  disputed_amount_paise?: number;
  attachments: { filename: string; data_base64: string }[];
}

/** A refusal from the API, with its stable code (e.g. NOT_ELIGIBLE_DISPUTE_OPEN). */
export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code: string | null = null,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit, what = "load this"): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { cache: "no-store", ...init });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiError(`Could not reach DisputeIQ to ${what}`, 0);
  }
  if (res.ok) return res.json();
  const body: unknown = await res.json().catch(() => null);
  if (body && typeof body === "object" && "code" in body && "message" in body) {
    throw new ApiError(String(body.message), res.status, String(body.code));
  }
  throw new ApiError(`Could not ${what} (${res.status})`, res.status);
}

const member = () => `/members/${currentMemberId()}`;

export const fetchTransaction = (id: number, signal?: AbortSignal) =>
  request<Transaction>(`${member()}/transactions/${id}`, { signal }, "load the transaction");

export const fetchDisputeForm = (signal?: AbortSignal) =>
  request<DisputeFormRules>("/dispute-form", { signal }, "load the form");

export const fetchCases = (signal?: AbortSignal) =>
  request<{ items: CaseSummary[] }>(`${member()}/disputes`, { signal }, "load your disputes");

export const fetchCase = (caseId: string, signal?: AbortSignal) =>
  request<CaseDetail>(
    `${member()}/disputes/${encodeURIComponent(caseId)}`,
    { signal },
    "load the case",
  );

export const submitDispute = (body: NewDispute) =>
  request<CaseDetail>(
    `${member()}/disputes`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) },
    "file the dispute",
  );

export const withdrawCase = (caseId: string) =>
  request<CaseDetail>(
    `${member()}/disputes/${encodeURIComponent(caseId)}/withdraw`,
    { method: "POST" },
    "withdraw the dispute",
  );

export const replyToCase = (
  caseId: string,
  body: { message: string; attachments: { filename: string; data_base64: string }[] },
) =>
  request<CaseDetail>(
    `${member()}/disputes/${encodeURIComponent(caseId)}/reply`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) },
    "send your reply",
  );
