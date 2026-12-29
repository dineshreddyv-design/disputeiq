"use client";

import Link from "next/link";
import { type ReactNode, useEffect, useState } from "react";

import type { CaseState } from "@/lib/api";
import { formatLongDate, formatPaise } from "@/lib/format";
import { STATE_LABEL, TIER_LABEL } from "@/lib/labels";
import { fetchOpsSummary, type OpsSummary } from "@/lib/review";

const REFRESH_MS = 15_000;

type State =
  { kind: "loading" } | { kind: "error"; message: string } | { kind: "ready"; s: OpsSummary };

export function OpsDashboard() {
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    let controller = new AbortController();
    const load = () => {
      controller.abort();
      controller = new AbortController();
      fetchOpsSummary(controller.signal)
        .then((s) => setState({ kind: "ready", s }))
        .catch((err: unknown) => {
          if (controller.signal.aborted) return;
          setState((prev) =>
            prev.kind === "ready"
              ? prev // keep the last numbers if a refresh fails
              : { kind: "error", message: err instanceof Error ? err.message : "Error" },
          );
        });
    };
    load();
    const id = setInterval(load, REFRESH_MS);
    return () => {
      clearInterval(id);
      controller.abort();
    };
  }, []);

  if (state.kind === "loading") return <p className="py-8 text-center text-muted">Loading…</p>;
  if (state.kind === "error") {
    return (
      <p role="alert" className="rounded-[var(--radius-card)] bg-warning-tint p-4 text-warning">
        {state.message}
      </p>
    );
  }
  const s = state.s;
  const budgetShare = s.auto_credit_daily_budget_paise
    ? s.auto_credit_used_today_paise / s.auto_credit_daily_budget_paise
    : 0;
  const states = (Object.keys(s.by_state) as CaseState[]).filter((k) => s.by_state[k] > 0);
  const tiers = Object.entries(s.open_by_tier) as [keyof OpsSummary["open_by_tier"], number][];

  return (
    <>
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="font-display text-2xl font-semibold">Ops dashboard</h1>
          <p className="text-sm text-muted">
            Business date {formatLongDate(s.today)} · refreshes every {REFRESH_MS / 1000} s
          </p>
        </div>
        <p
          className="inline-flex items-center gap-2 rounded-full border border-line bg-card px-3 py-1.5 text-sm font-medium"
          data-testid="auto-resolution"
        >
          <span aria-hidden="true">{s.auto_resolution_on ? "●" : "○"}</span>
          Automatic resolution: {s.auto_resolution_on ? "On" : "Off"}
          <span className="text-xs text-muted">(read-only, automation.yaml)</span>
        </p>
      </div>

      <ul
        className="mt-5 grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-6"
        aria-label="Headline numbers"
      >
        <Tile label="Open cases" value={s.open_cases} />
        <Tile
          label="Past due"
          value={s.past_due}
          warn={s.past_due > 0}
          href="/review?view=open&due=overdue"
        />
        <Tile label="Due in 2 days" value={s.due_soon} href="/review?view=open&due=soon" />
        <Tile label="Need a decision" value={s.awaiting_decision} href="/review" />
        <Tile label="Awaiting 2nd analyst" value={s.awaiting_second_analyst} href="/review" />
        <Tile label="Awaiting customer" value={s.awaiting_customer} href="/review?view=customer" />
      </ul>

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Panel title="Instant-credit budget today">
          <p className="font-display text-2xl font-semibold tabular-nums">
            {formatPaise(s.auto_credit_used_today_paise)}
            <span className="text-base font-normal text-muted">
              {" "}
              of {formatPaise(s.auto_credit_daily_budget_paise)}
            </span>
          </p>
          <Meter
            share={budgetShare}
            label={`${budgetShare > 0 && budgetShare < 0.01 ? "Under 1%" : `${Math.round(budgetShare * 100)}%`} of today's budget used`}
          />
          <p className="mt-2 text-sm text-muted">
            {s.instant_credits_today} instant credit{s.instant_credits_today === 1 ? "" : "s"} today
            · {formatPaise(s.credited_today_paise)} credited today in total (all tiers)
          </p>
        </Panel>

        <Panel title="Late-case compensation today">
          <p className="font-display text-2xl font-semibold tabular-nums">
            {formatPaise(s.compensation_auto_used_today_paise)}
            <span className="text-base font-normal text-muted">
              {" "}
              of {formatPaise(s.compensation_daily_budget_paise)} paid automatically
            </span>
          </p>
          <p className="mt-2 text-sm text-muted">
            {formatPaise(s.compensation_paid_today_paise)} paid in total, including amounts an
            analyst approved
          </p>
          <Link
            href="/review?view=compensation"
            data-testid="compensation-to-approve"
            className="mt-2 inline-flex min-h-11 items-center font-medium text-primary hover:underline"
          >
            {s.compensation_to_approve} waiting for an analyst
          </Link>
        </Panel>

        <Panel title="Merchant guard">
          <p className="text-sm text-muted">
            Auto-credit pauses for a merchant with more than {s.merchant_guard_limit} disputes in a
            day.
          </p>
          {s.paused_merchants.length === 0 ? (
            <p className="mt-3 font-medium" data-testid="paused-merchants">
              No merchants paused today
            </p>
          ) : (
            <ul className="mt-3 space-y-1" data-testid="paused-merchants">
              {s.paused_merchants.map((m) => (
                <li key={m.merchant_name} className="flex justify-between gap-2">
                  <span className="font-medium">
                    <span aria-hidden="true">⏸ </span>
                    {m.merchant_name} <span className="text-warning">paused</span>
                  </span>
                  <span className="tabular-nums">{m.disputes_today} disputes today</span>
                </li>
              ))}
            </ul>
          )}
        </Panel>

        <Panel title="Open cases by tier">
          <Bars
            rows={tiers.map(([k, n]) => ({ key: k, label: TIER_LABEL[k], value: n }))}
            unit="case"
          />
        </Panel>

        <Panel title="All cases by status">
          {states.length === 0 ? (
            <p className="text-muted">No cases yet.</p>
          ) : (
            <Bars
              rows={states.map((k) => ({ key: k, label: STATE_LABEL[k], value: s.by_state[k] }))}
              unit="case"
            />
          )}
        </Panel>
      </div>
    </>
  );
}

function Tile({
  label,
  value,
  warn = false,
  href,
}: {
  label: string;
  value: number;
  warn?: boolean;
  href?: string;
}) {
  const body = (
    <>
      <span className="text-sm text-muted">{label}</span>
      <span className="mt-1 flex items-baseline gap-2">
        <span className="font-display text-3xl font-semibold tabular-nums text-ink">{value}</span>
        {warn && (
          <span className="text-xs font-semibold text-warning">
            <span aria-hidden="true">⚠ </span>needs action
          </span>
        )}
      </span>
    </>
  );
  const cls = `flex min-h-24 flex-col rounded-[var(--radius-card)] border bg-card p-4 ${
    warn ? "border-warning" : "border-line"
  }`;
  return (
    <li data-testid="stat-tile">
      {href ? (
        <Link
          href={href}
          className={`${cls} hover:border-primary focus-visible:outline-2 focus-visible:outline-primary`}
        >
          {body}
        </Link>
      ) : (
        <div className={cls}>{body}</div>
      )}
    </li>
  );
}

function Panel({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-[var(--radius-card)] border border-line bg-card p-4">
      <h2 className="font-display text-lg font-semibold">{title}</h2>
      <div className="mt-3">{children}</div>
    </section>
  );
}

/** One measure against its limit: a thin single-hue bar on a recessive track. */
function Meter({ share, label }: { share: number; label: string }) {
  const pct = Math.min(100, Math.max(0, share * 100));
  return (
    <div className="mt-3">
      <div
        role="meter"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(pct)}
        aria-label={label}
        title={label}
        className="h-3 w-full rounded-[4px] bg-line"
      >
        <div className="h-3 rounded-[4px] bg-primary" style={{ width: `${pct}%` }} />
      </div>
      <p className="mt-1 text-xs text-muted">{label}</p>
    </div>
  );
}

/**
 * Horizontal bars for one series (so one hue, no legend). Every bar is labelled with its name
 * and count, which doubles as the table view; hovering a bar shows the same as a tooltip.
 */
function Bars({
  rows,
  unit,
}: {
  rows: { key: string; label: string; value: number }[];
  unit: string;
}) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <ul className="space-y-2">
      {rows.map((r) => {
        const text = `${r.label}: ${r.value} ${unit}${r.value === 1 ? "" : "s"}`;
        return (
          <li
            key={r.key}
            className="grid grid-cols-[minmax(0,10rem)_1fr_2.5rem] items-center gap-3 text-sm"
            title={text}
          >
            <span className="truncate">{r.label}</span>
            <span aria-hidden="true" className="h-2.5 rounded-[4px] bg-ground">
              <span
                className="block h-2.5 rounded-[4px] bg-primary"
                style={{ width: r.value ? `max(4px, ${(r.value / max) * 100}%)` : 0 }}
              />
            </span>
            <span className="text-right font-semibold tabular-nums">
              {r.value}
              <span className="sr-only"> {unit}s</span>
            </span>
          </li>
        );
      })}
    </ul>
  );
}
