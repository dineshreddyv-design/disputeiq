"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { ScreenHeader } from "@/components/ScreenHeader";
import { StatusChip } from "@/components/StatusChip";
import { type CaseSummary, fetchCases } from "@/lib/api";
import { REASONS } from "@/lib/disputes";
import { formatLongDate, formatPaise, formatShortDate } from "@/lib/format";

type State =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "ready"; items: CaseSummary[] };

export function DisputesList() {
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    fetchCases(controller.signal)
      .then((page) => setState({ kind: "ready", items: page.items }))
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setState({
          kind: "error",
          message: err instanceof Error ? err.message : "Something went wrong",
        });
      });
    return () => controller.abort();
  }, []);

  return (
    <>
      <ScreenHeader title="My disputes" subtitle="Every dispute you've filed, newest first" />
      <div className="px-4 pt-4" aria-busy={state.kind === "loading"}>
        {state.kind === "loading" && (
          <p className="py-8 text-center text-muted">Loading disputes…</p>
        )}
        {state.kind === "error" && (
          <p role="alert" className="rounded-[var(--radius-card)] bg-warning-tint p-4 text-warning">
            {state.message}. Is the API running? (<code>.\scripts\up.ps1</code>)
          </p>
        )}
        {state.kind === "ready" && state.items.length === 0 && (
          <div className="rounded-[var(--radius-card)] border border-line bg-card p-4 text-center">
            <p>You haven&apos;t filed any disputes.</p>
            <Link
              href="/app/transactions"
              className="mt-2 inline-flex min-h-11 items-center font-semibold text-primary hover:underline"
            >
              Go to transactions
            </Link>
          </div>
        )}
        {state.kind === "ready" && state.items.length > 0 && (
          <>
            <CaseGroup title="Open" items={state.items.filter((c) => c.is_open)} />
            <CaseGroup title="Closed" items={state.items.filter((c) => !c.is_open)} />
          </>
        )}
      </div>
    </>
  );
}

function CaseGroup({ title, items }: { title: string; items: CaseSummary[] }) {
  if (items.length === 0) return null;
  return (
    <section aria-labelledby={`group-${title}`} className="mb-5">
      <h2 id={`group-${title}`} className="mb-2 font-display text-base font-semibold">
        {title} <span className="font-normal text-muted">({items.length})</span>
      </h2>
      <ul className="divide-y divide-line overflow-hidden rounded-[var(--radius-card)] border border-line bg-card">
        {items.map((c) => (
          <li key={c.case_id}>
            <Link
              href={`/app/disputes/${c.case_id}`}
              data-testid="case-row"
              className="flex min-h-11 items-center gap-3 px-4 py-3 hover:bg-ground focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-primary"
            >
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium">{c.transaction.merchant_name}</p>
                <p className="truncate text-sm text-muted">{REASONS[c.reason_code].label}</p>
                <p className="truncate text-xs text-muted">
                  {c.case_id} · paid {formatShortDate(c.transaction.txn_date)}
                </p>
                {c.is_open && (
                  <p className="truncate text-xs text-muted">
                    Resolve by {formatLongDate(c.tat_due_date)}
                  </p>
                )}
              </div>
              <div className="flex shrink-0 flex-col items-end gap-1">
                <p className="font-semibold tabular-nums">{formatPaise(c.disputed_amount_paise)}</p>
                <StatusChip state={c.state} />
              </div>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
