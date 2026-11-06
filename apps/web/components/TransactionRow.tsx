import Link from "next/link";

import type { Transaction } from "@/lib/api";
import { formatPaise, formatShortDate } from "@/lib/format";

const SHORT_LABEL = { CREDIT_CARD: "Credit", DEBIT_CARD: "Debit", UPI: "UPI" } as const;

/** "Credit ••8812", "Debit ••4417" or "UPI": short so the row fits on small phones. */
function instrumentText(t: Transaction): string {
  const { type, masked_id } = t.instrument;
  return type === "UPI" ? "UPI" : `${SHORT_LABEL[type]} ${masked_id}`;
}

function Action({ t }: { t: Transaction }) {
  const e = t.dispute_eligibility;
  const what = `${t.merchant.name}, ${formatPaise(t.amount_paise)}, ${formatShortDate(t.txn_date)}`;
  switch (e.status) {
    case "ELIGIBLE":
      return (
        <Link
          href={`/app/disputes/new?txn=${t.id}`}
          aria-label={`Dispute ${what}`}
          className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-[var(--radius-button)] border border-primary px-3 text-sm font-semibold text-primary hover:bg-primary-tint focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
        >
          Dispute
        </Link>
      );
    case "REFUNDED":
      return (
        <span className="text-sm font-medium text-success">
          {e.refunded_on ? `Refunded ${formatShortDate(e.refunded_on)}` : "Refunded"}
        </span>
      );
    case "DISPUTE_OPEN":
      return (
        <Link
          href={`/app/disputes/${e.case_id}`}
          aria-label={`Dispute open for ${what}, case ${e.case_id}`}
          className="inline-flex min-h-11 items-center rounded-[var(--radius-button)] bg-warning-tint px-3 text-sm font-semibold text-warning hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-warning"
        >
          Dispute open
        </Link>
      );
    case "NOT_SETTLED":
      return <span className="text-sm text-muted">Pending</span>;
    case "TOO_OLD":
      return (
        <span className="text-sm text-muted" title="Older than the dispute window">
          Past window
        </span>
      );
  }
}

export function TransactionRow({ t }: { t: Transaction }) {
  return (
    <li className="flex items-center gap-3 px-4 py-3" data-testid="txn-row" data-txn-id={t.id}>
      <span
        aria-hidden="true"
        className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary-tint font-display text-base font-semibold text-primary"
      >
        {t.merchant.name.charAt(0)}
      </span>
      <div className="min-w-0 flex-1">
        <p className="truncate font-medium">{t.merchant.name}</p>
        <p className="truncate text-sm text-muted">
          {formatShortDate(t.txn_date)} · {instrumentText(t)}
        </p>
      </div>
      <div className="flex shrink-0 flex-col items-end gap-1">
        <p className="font-semibold tabular-nums">{formatPaise(t.amount_paise)}</p>
        <Action t={t} />
      </div>
    </li>
  );
}
