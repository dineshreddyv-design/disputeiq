export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

/** No sign-in this sprint: the demo member is Rahul M. */
export const DEMO_MEMBER_ID = Number(process.env.NEXT_PUBLIC_DEMO_MEMBER_ID ?? 1);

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
  const res = await fetch(`${API_URL}/members/${DEMO_MEMBER_ID}/transactions?${params}`, {
    signal,
    cache: "no-store",
  });
  if (!res.ok) throw new Error(`Could not load transactions (${res.status})`);
  return res.json();
}
