import { ApiError, API_URL, type CaseState, type InstrumentType, type ReasonCode } from "@/lib/api";
import { currentStaffId } from "@/lib/staff";

export interface StaffOption {
  id: string;
  name: string;
  role: "ANALYST" | "OPS";
}

export interface WorkbenchOptions {
  staff: StaffOption[];
  decline_reasons: { id: string; label: string }[];
  info_request_templates: { id: string; title: string; message: string }[];
  max_info_requests_per_case: number;
}

export interface QueueItem {
  case_id: string;
  state: CaseState;
  tier: number | null;
  reason_code: ReasonCode;
  instrument_type: InstrumentType;
  merchant_name: string;
  member_name: string;
  disputed_amount_paise: number;
  tat_due_date: string;
  overdue: boolean;
  created_at: string;
  awaiting_second_analyst: boolean;
  proposed_by: string | null;
}

export interface AuditEventItem {
  id: number;
  at: string;
  actor_type: "MEMBER" | "AGENT" | "RULES" | "HUMAN" | "SYSTEM";
  actor_id: string;
  action: string;
  rationale: string | null;
  inputs: Record<string, unknown>;
  outputs: Record<string, unknown>;
}

export interface ReviewCase {
  case_id: string;
  state: CaseState;
  tier: number | null;
  reason_code: ReasonCode;
  disputed_amount_paise: number;
  credited_amount_paise: number;
  tat_due_date: string;
  overdue: boolean;
  created_at: string;
  description: string | null;
  transaction: {
    id: number;
    txn_date: string;
    amount_paise: number;
    merchant_name: string;
    instrument_type: InstrumentType;
    instrument_label: string;
    instrument_masked_id: string;
    rrn_or_utr: string;
    status: string;
    refund_status: string;
    refunded_on: string | null;
  };
  member: {
    id: number;
    name: string;
    account_opened_on: string;
    account_age_days: number;
    fraud_flag: boolean;
    disputes_last_90_days: number;
  };
  attachments: { id: number; filename: string; content_type: string; size_bytes: number }[];
  credits: {
    credit_type: string;
    amount_paise: number;
    status: "PENDING" | "POSTED";
    requested_by: string;
    posted_at: string | null;
  }[];
  classification:
    | {
        failed: false;
        category: string;
        confidence: number;
        reason: string;
        mentions?: string[]; // absent on cases classified before classify_v2
        prompt_version: string | null;
      }
    | { failed: true; error: string | null }
    | null;
  evidence: { complete?: boolean; findings?: string[] } | null;
  rule_decisions: AuditEventItem[];
  audit: AuditEventItem[];
  proposal: {
    decision: "APPROVE" | "DECLINE";
    decline_reason: string | null;
    note: string | null;
    proposed_by: string;
    proposed_at: string;
  } | null;
  actions: {
    can_decide: boolean;
    needs_two_analysts: boolean;
    can_confirm: boolean;
    can_send_back: boolean;
    can_request_info: boolean;
    info_requests_left: number;
    blocked_reason: string | null;
  };
  compensation: {
    status: "ACCRUING" | "DUE" | "NEEDS_ANALYST" | "POSTING" | "PAID";
    late_days: number;
    amount_paise: number;
    can_approve: boolean;
  } | null;
}

export interface DecisionResult {
  outcome: string;
  message: string;
  case: ReviewCase;
}

export interface OpsSummary {
  today: string;
  by_state: Record<CaseState, number>;
  open_by_tier: Record<"0" | "1" | "2" | "3" | "untiered", number>;
  open_cases: number;
  past_due: number;
  due_soon: number;
  awaiting_decision: number;
  awaiting_second_analyst: number;
  awaiting_customer: number;
  auto_credit_used_today_paise: number;
  auto_credit_daily_budget_paise: number;
  instant_credits_today: number;
  credited_today_paise: number;
  paused_merchants: { merchant_name: string; disputes_today: number }[];
  merchant_guard_limit: number;
  auto_resolution_on: boolean;
  compensation_auto_used_today_paise: number;
  compensation_daily_budget_paise: number;
  compensation_paid_today_paise: number;
  compensation_to_approve: number;
}

async function staffRequest<T>(
  path: string,
  init: RequestInit = {},
  what = "load this",
): Promise<T> {
  const headers = new Headers(init.headers);
  const staff = currentStaffId();
  if (staff) headers.set("X-Demo-Staff", staff);
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { cache: "no-store", ...init, headers });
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

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

const casePath = (id: string) => `/review/cases/${encodeURIComponent(id)}`;

export const fetchWorkbenchOptions = (signal?: AbortSignal) =>
  staffRequest<WorkbenchOptions>("/staff", { signal }, "load the staff list");

export function fetchQueue(params: Record<string, string>, signal?: AbortSignal) {
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== ""));
  return staffRequest<{ today: string; items: QueueItem[] }>(
    `/review/cases?${q}`,
    { signal },
    "load the queue",
  );
}

export const fetchReviewCase = (id: string, signal?: AbortSignal) =>
  staffRequest<ReviewCase>(casePath(id), { signal }, "load the case");

export const decideCase = (
  id: string,
  body: { decision: "APPROVE" | "DECLINE"; decline_reason?: string; note?: string },
) => staffRequest<DecisionResult>(`${casePath(id)}/decide`, json(body), "record the decision");

export const confirmProposal = (id: string, note?: string) =>
  staffRequest<DecisionResult>(`${casePath(id)}/confirm`, json({ note }), "confirm");

export const sendBackProposal = (id: string, note?: string) =>
  staffRequest<DecisionResult>(`${casePath(id)}/send-back`, json({ note }), "send it back");

export const requestInfo = (id: string, templateId: string) =>
  staffRequest<DecisionResult>(
    `${casePath(id)}/request-info`,
    json({ template_id: templateId }),
    "send the message",
  );

export const approveCompensation = (id: string) =>
  staffRequest<DecisionResult>(
    `${casePath(id)}/approve-compensation`,
    { method: "POST" },
    "approve the compensation",
  );

export const fetchOpsSummary = (signal?: AbortSignal) =>
  staffRequest<OpsSummary>("/ops/summary", { signal }, "load the dashboard");

/** Fetch an attachment with the staff header and hand it to the browser as a download. */
export async function downloadAttachment(caseId: string, attachmentId: number, filename: string) {
  const staff = currentStaffId();
  const res = await fetch(`${API_URL}${casePath(caseId)}/attachments/${attachmentId}`, {
    headers: staff ? { "X-Demo-Staff": staff } : {},
  });
  if (!res.ok) throw new ApiError(`Could not download ${filename} (${res.status})`, res.status);
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}
