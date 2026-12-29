"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { OverdueFlag, StateBadge, TierBadge } from "@/components/workbench/StateBadge";
import { instrumentName } from "@/lib/disputes";
import { formatLongDate, formatPaise } from "@/lib/format";
import { REASON_SHORT } from "@/lib/labels";
import { fetchQueue, type QueueItem } from "@/lib/review";

const VIEWS = [
  { id: "decision", label: "Needs decision", params: { state: "DECISION_PENDING" } },
  { id: "customer", label: "Awaiting customer", params: { state: "AWAITING_CUSTOMER" } },
  {
    id: "compensation",
    label: "Compensation to approve",
    params: { compensation_waiting: "true" },
  },
  { id: "open", label: "All open", params: { open_only: "true" } },
  { id: "all", label: "All cases", params: {} },
] as const;

const FILTERS = {
  tier: [
    ["", "Any tier"],
    ["0", "Tier 0"],
    ["1", "Tier 1"],
    ["2", "Tier 2"],
    ["3", "Tier 3"],
  ],
  reason_code: [["", "Any reason"], ...Object.entries(REASON_SHORT)],
  instrument: [
    ["", "Any instrument"],
    ["CREDIT_CARD", "Credit card"],
    ["DEBIT_CARD", "Debit card"],
    ["UPI", "UPI"],
  ],
  due: [
    ["", "Any due date"],
    ["overdue", "Past due"],
    ["soon", "Due in 2 days"],
  ],
} as const;

type FilterKey = keyof typeof FILTERS;
const FILTER_LABEL: Record<FilterKey, string> = {
  tier: "Tier",
  reason_code: "Reason",
  instrument: "Instrument",
  due: "Due date",
};

type State =
  { kind: "loading" } | { kind: "error"; message: string } | { kind: "ready"; items: QueueItem[] };

export function CaseQueue() {
  const router = useRouter();
  const params = useSearchParams();
  const view = VIEWS.find((v) => v.id === params.get("view")) ?? VIEWS[0];
  const filters = Object.fromEntries(
    (Object.keys(FILTERS) as FilterKey[]).map((k) => [k, params.get(k) ?? ""]),
  ) as Record<FilterKey, string>;
  const key = JSON.stringify([view.id, filters]);
  const [loaded, setLoaded] = useState<{ key: string; state: State } | null>(null);
  const state: State = loaded?.key === key ? loaded.state : { kind: "loading" };

  useEffect(() => {
    const controller = new AbortController();
    const [viewId, f] = JSON.parse(key) as [string, Record<string, string>];
    const v = VIEWS.find((x) => x.id === viewId) ?? VIEWS[0];
    fetchQueue({ ...v.params, ...f }, controller.signal)
      .then((res) => setLoaded({ key, state: { kind: "ready", items: res.items } }))
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setLoaded({
          key,
          state: { kind: "error", message: err instanceof Error ? err.message : "Error" },
        });
      });
    return () => controller.abort();
  }, [key]);

  function update(changes: Record<string, string>) {
    const next = new URLSearchParams(params);
    Object.entries(changes).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)));
    router.replace(`/review${next.size ? `?${next}` : ""}`);
  }

  return (
    <>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="font-display text-2xl font-semibold">Case queue</h1>
          <p className="text-sm text-muted">Earliest due date first, so past-due cases lead.</p>
        </div>
      </div>

      <div role="group" aria-label="Which cases" className="mt-4 flex flex-wrap gap-2">
        {VIEWS.map((v) => (
          <button
            key={v.id}
            type="button"
            aria-pressed={v.id === view.id}
            onClick={() => update({ view: v.id === "decision" ? "" : v.id })}
            className={`min-h-11 rounded-full border px-4 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary ${
              v.id === view.id
                ? "border-primary bg-primary text-white"
                : "border-line bg-card hover:border-primary"
            }`}
          >
            {v.label}
          </button>
        ))}
      </div>

      <div className="mt-3 flex flex-wrap gap-2">
        {(Object.keys(FILTERS) as FilterKey[]).map((k) => (
          <label key={k} className="text-sm">
            <span className="sr-only">{FILTER_LABEL[k]}</span>
            <select
              value={filters[k]}
              onChange={(e) => update({ [k]: e.target.value })}
              className="min-h-11 rounded-[var(--radius-button)] border border-line bg-card px-3"
            >
              {FILTERS[k].map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
        ))}
      </div>

      <section aria-busy={state.kind === "loading"} className="mt-4">
        {state.kind === "loading" && <p className="py-8 text-center text-muted">Loading cases…</p>}
        {state.kind === "error" && (
          <p role="alert" className="rounded-[var(--radius-card)] bg-warning-tint p-4 text-warning">
            {state.message}
          </p>
        )}
        {state.kind === "ready" && state.items.length === 0 && (
          <p className="rounded-[var(--radius-card)] border border-line bg-card p-6 text-center text-muted">
            No cases match. Nice work.
          </p>
        )}
        {state.kind === "ready" && state.items.length > 0 && (
          <div className="overflow-x-auto rounded-[var(--radius-card)] border border-line bg-card">
            <table className="w-full min-w-[760px] text-left text-sm">
              <caption className="sr-only">Cases, earliest due date first</caption>
              <thead className="border-b border-line text-xs uppercase tracking-wide text-muted">
                <tr>
                  <th scope="col" className="px-4 py-3 font-semibold">
                    Case
                  </th>
                  <th scope="col" className="px-4 py-3 font-semibold">
                    Member · merchant
                  </th>
                  <th scope="col" className="px-4 py-3 font-semibold">
                    Reason
                  </th>
                  <th scope="col" className="px-4 py-3 text-right font-semibold">
                    Amount
                  </th>
                  <th scope="col" className="px-4 py-3 font-semibold">
                    Tier
                  </th>
                  <th scope="col" className="px-4 py-3 font-semibold">
                    Status
                  </th>
                  <th scope="col" className="px-4 py-3 font-semibold">
                    Due
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {state.items.map((c) => (
                  <tr key={c.case_id} data-testid="queue-row" className="hover:bg-ground">
                    <td className="px-4 py-3">
                      <Link
                        href={`/review/${c.case_id}`}
                        className="inline-flex min-h-11 items-center font-semibold text-primary hover:underline"
                      >
                        {c.case_id}
                      </Link>
                    </td>
                    <td className="px-4 py-3">
                      <div className="font-medium">{c.member_name}</div>
                      <div className="text-muted">
                        {c.merchant_name} · {instrumentName(c.instrument_type, "").trim()}
                      </div>
                    </td>
                    <td className="px-4 py-3">{REASON_SHORT[c.reason_code]}</td>
                    <td className="px-4 py-3 text-right font-semibold tabular-nums">
                      {formatPaise(c.disputed_amount_paise)}
                    </td>
                    <td className="px-4 py-3">
                      <TierBadge tier={c.tier} />
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex flex-col items-start gap-1">
                        <StateBadge state={c.state} />
                        {c.awaiting_second_analyst && (
                          <span className="text-xs font-semibold text-primary">
                            Awaiting 2nd analyst
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="whitespace-nowrap px-4 py-3">
                      <div>{formatLongDate(c.tat_due_date)}</div>
                      {c.overdue && <OverdueFlag />}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
