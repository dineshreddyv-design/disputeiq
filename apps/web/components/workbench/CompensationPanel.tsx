"use client";

import { useState } from "react";

import { formatPaise } from "@/lib/format";
import { approveCompensation, type ReviewCase } from "@/lib/review";

const STATUS_TEXT: Record<NonNullable<ReviewCase["compensation"]>["status"], string> = {
  ACCRUING: "Building up. Paid only if the case is approved.",
  DUE: "The hourly check will pay this automatically.",
  NEEDS_ANALYST: "Needs an analyst: not paid automatically.",
  POSTING: "Started. Waiting for the ledger to confirm.",
  PAID: "Paid.",
};

/** Late-case compensation: how late, how much, and the approval when a person is needed. */
export function CompensationPanel({
  c,
  onChange,
}: {
  c: ReviewCase;
  onChange: (next: ReviewCase) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const comp = c.compensation;
  if (!comp) return null;

  async function approve() {
    setBusy(true);
    setError(null);
    try {
      onChange((await approveCompensation(c.case_id)).case);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      aria-label="Late-case compensation"
      data-testid="compensation-panel"
      className="rounded-[var(--radius-card)] border border-line bg-card p-4"
    >
      <h2 className="font-display text-lg font-semibold">Late-case compensation</h2>
      <p className="mt-2 font-display text-2xl font-semibold tabular-nums">
        {formatPaise(comp.amount_paise)}
      </p>
      <p className="text-sm text-muted">
        {comp.late_days} day{comp.late_days === 1 ? "" : "s"} late · on top of the refund
      </p>
      <p className="mt-2 text-sm">{STATUS_TEXT[comp.status]}</p>
      {error && (
        <p
          role="alert"
          className="mt-3 rounded-[var(--radius-button)] bg-warning-tint p-3 text-sm text-warning"
        >
          {error}
        </p>
      )}
      {comp.can_approve && (
        <button
          type="button"
          disabled={busy}
          onClick={() => void approve()}
          className="mt-3 inline-flex min-h-11 w-full items-center justify-center rounded-[var(--radius-button)] bg-primary px-4 font-semibold text-white hover:bg-primary/90 disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
        >
          {busy ? "Working…" : `Approve ${formatPaise(comp.amount_paise)} compensation`}
        </button>
      )}
    </section>
  );
}
