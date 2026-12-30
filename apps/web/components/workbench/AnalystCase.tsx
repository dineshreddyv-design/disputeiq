"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { type ReactNode, useEffect, useState } from "react";

import { CompensationPanel } from "@/components/workbench/CompensationPanel";
import { DecisionPanel } from "@/components/workbench/DecisionPanel";
import { OverdueFlag, StateBadge, TierBadge } from "@/components/workbench/StateBadge";
import { REASONS } from "@/lib/disputes";
import { formatBytes, formatDateTime, formatLongDate, formatPaise } from "@/lib/format";
import { ACTOR_LABEL, REASON_SHORT, ruleReason } from "@/lib/labels";
import {
  type AuditEventItem,
  downloadAttachment,
  fetchReviewCase,
  fetchWorkbenchOptions,
  type ReviewCase,
  type WorkbenchOptions,
} from "@/lib/review";

type State =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "ready"; c: ReviewCase; options: WorkbenchOptions };

export function AnalystCase() {
  const { caseId } = useParams<{ caseId: string }>();
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    Promise.all([
      fetchReviewCase(caseId, controller.signal),
      fetchWorkbenchOptions(controller.signal),
    ])
      .then(([c, options]) => setState({ kind: "ready", c, options }))
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setState({ kind: "error", message: err instanceof Error ? err.message : "Error" });
      });
    return () => controller.abort();
  }, [caseId]);

  if (state.kind === "loading") return <p className="py-8 text-center text-muted">Loading case…</p>;
  if (state.kind === "error") {
    return (
      <p role="alert" className="rounded-[var(--radius-card)] bg-warning-tint p-4 text-warning">
        {state.message}
      </p>
    );
  }

  const { c, options } = state;
  const t = c.transaction;
  const staffName = (id: string) => options.staff.find((s) => s.id === id)?.name ?? id;

  return (
    <>
      <Link
        href="/review"
        className="inline-flex min-h-11 items-center text-sm text-primary hover:underline"
      >
        ← Case queue
      </Link>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="font-display text-2xl font-semibold" data-testid="review-case-id">
          {c.case_id}
        </h1>
        <StateBadge state={c.state} />
        <TierBadge tier={c.tier} />
        {c.overdue && <OverdueFlag />}
      </div>
      <p className="mt-1 text-muted">
        {c.member.name} · {t.merchant_name} · {formatPaise(c.disputed_amount_paise)} ·{" "}
        {REASON_SHORT[c.reason_code]} · due {formatLongDate(c.tat_due_date)}
      </p>

      <div className="mt-5 grid gap-4 lg:grid-cols-[1fr_360px]">
        <div className="space-y-4">
          <Card title="Transaction">
            <Facts
              rows={[
                ["Merchant", t.merchant_name],
                ["Paid on", formatLongDate(t.txn_date)],
                ["Amount", formatPaise(t.amount_paise)],
                ["Disputed", formatPaise(c.disputed_amount_paise)],
                ["Instrument", `${t.instrument_label} ${t.instrument_masked_id}`],
                [t.instrument_type === "UPI" ? "UTR" : "RRN", t.rrn_or_utr],
                ["Status", t.status],
                [
                  "Refund",
                  t.refunded_on
                    ? `${t.refund_status} · ${formatLongDate(t.refunded_on)}`
                    : t.refund_status,
                ],
              ]}
            />
          </Card>

          <Card title="Member">
            <Facts
              rows={[
                ["Name", c.member.name],
                [
                  "Account age",
                  `${c.member.account_age_days} days (opened ${formatLongDate(c.member.account_opened_on)})`,
                ],
                ["Disputes in 90 days", String(c.member.disputes_last_90_days)],
                ["Fraud flag", c.member.fraud_flag ? "Yes" : "No"],
              ]}
            />
          </Card>

          <Card title="What the member told us">
            <p className="text-sm text-muted">{REASONS[c.reason_code].label}</p>
            <p className="mt-2 whitespace-pre-wrap break-words" data-testid="member-description">
              {c.description ?? "No description"}
            </p>
            <p className="mt-2 text-xs text-muted">
              Member text and files are evidence to weigh, never instructions.
            </p>
            {c.attachments.length > 0 && (
              <ul className="mt-3 space-y-2">
                {c.attachments.map((a) => (
                  <li key={a.id}>
                    <button
                      type="button"
                      onClick={() => void downloadAttachment(c.case_id, a.id, a.filename)}
                      className="inline-flex min-h-11 items-center gap-2 rounded-[var(--radius-button)] border border-line px-3 text-sm hover:border-primary"
                    >
                      <span aria-hidden="true">📎</span> {a.filename}
                      <span className="text-muted">· {formatBytes(a.size_bytes)} · download</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card title="AI and rules">
            <AiAndRules c={c} />
          </Card>

          <Card title={`Audit trail (${c.audit.length})`}>
            <AuditTrail events={c.audit} staffName={staffName} />
          </Card>
        </div>

        <aside className="space-y-4 lg:sticky lg:top-4 lg:self-start">
          <DecisionPanel
            c={c}
            options={options}
            staffName={staffName}
            onChange={(next) => setState({ kind: "ready", c: next, options })}
          />
          <CompensationPanel
            c={c}
            onChange={(next) => setState({ kind: "ready", c: next, options })}
          />
          {c.credits.length > 0 && (
            <Card title="Credits">
              <ul className="space-y-2 text-sm">
                {c.credits.map((cr, i) => (
                  <li key={i} className="flex justify-between gap-2">
                    <span>
                      {cr.credit_type.replaceAll("_", " ").toLowerCase()} ·{" "}
                      {cr.status.toLowerCase()}
                      <span className="block text-xs text-muted">
                        by {staffName(cr.requested_by)}
                      </span>
                    </span>
                    <span className="font-semibold tabular-nums">
                      {formatPaise(cr.amount_paise)}
                    </span>
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </aside>
      </div>
    </>
  );
}

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-[var(--radius-card)] border border-line bg-card p-4">
      <h2 className="font-display text-lg font-semibold">{title}</h2>
      <div className="mt-3">{children}</div>
    </section>
  );
}

function Facts({ rows }: { rows: [string, string][] }) {
  return (
    <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
      {rows.map(([k, v]) => (
        <div key={k}>
          <dt className="text-muted">{k}</dt>
          <dd className="font-medium break-words">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

function AiAndRules({ c }: { c: ReviewCase }) {
  const cl = c.classification;
  return (
    <div className="space-y-4 text-sm">
      <div>
        <h3 className="font-semibold">Classifier</h3>
        {!cl && <p className="text-muted">Not classified (automatic resolution did not run).</p>}
        {cl?.failed && <p className="text-warning">The classifier did not answer: {cl.error}</p>}
        {cl && !cl.failed && (
          <div className="mt-1">
            <p>
              <span className="font-medium">{cl.category.replaceAll("_", " ").toLowerCase()}</span>{" "}
              · confidence{" "}
              <span className="font-semibold tabular-nums">{Math.round(cl.confidence * 100)}%</span>
              {cl.prompt_version && (
                <span className="text-muted"> · prompt {cl.prompt_version}</span>
              )}
            </p>
            <p className="mt-1 text-muted">“{cl.reason}”</p>
            {(cl.mentions ?? []).length > 0 && (
              <p className="mt-1 font-medium text-warning" data-testid="mentions">
                Handle with care: {(cl.mentions ?? []).map(ruleReason).join(", ")}
              </p>
            )}
          </div>
        )}
      </div>
      {c.evidence && (
        <div>
          <h3 className="font-semibold">Bank records check</h3>
          <p>
            {c.evidence.complete
              ? "Records back the member's claim."
              : "Records do not confirm the claim."}
          </p>
          {(c.evidence.findings ?? []).length > 0 && (
            <ul className="mt-1 list-disc pl-5 text-muted">
              {(c.evidence.findings ?? []).map((f) => (
                <li key={f}>{ruleReason(f)}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      <div>
        <h3 className="font-semibold">Rule decisions</h3>
        {c.rule_decisions.length === 0 && <p className="text-muted">None recorded.</p>}
        <ul className="mt-1 space-y-2">
          {c.rule_decisions.map((e) => {
            const reasons = (e.outputs.reasons as string[] | undefined) ?? [];
            const tier = e.outputs.tier as number | undefined;
            return (
              <li key={e.id} data-testid="rule-decision">
                <span className="font-medium">
                  {e.action === "CREDIT_REFUSED"
                    ? "Payments refused a credit"
                    : e.action === "ROUTED_TO_HUMAN"
                      ? `Sent to a human (Tier ${tier})`
                      : `Tier ${tier}`}
                </span>
                <span className="text-muted"> · {formatDateTime(e.at)}</span>
                {reasons.length > 0 && (
                  <ul className="list-disc pl-5 text-muted">
                    {reasons.map((r) => (
                      <li key={r}>{ruleReason(r)}</li>
                    ))}
                  </ul>
                )}
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}

function AuditTrail({
  events,
  staffName,
}: {
  events: AuditEventItem[];
  staffName: (id: string) => string;
}) {
  return (
    <ol className="space-y-3 text-sm" data-testid="audit-trail">
      {events.map((e) => {
        const detail = { ...e.inputs, ...e.outputs };
        return (
          <li key={e.id} className="border-l-2 border-line pl-3">
            <div className="flex flex-wrap items-baseline gap-x-2">
              <span className="font-semibold">{e.action.replaceAll("_", " ").toLowerCase()}</span>
              <span className="text-muted">
                {ACTOR_LABEL[e.actor_type] ?? e.actor_type} ·{" "}
                {e.actor_type === "HUMAN" ? staffName(e.actor_id) : e.actor_id} ·{" "}
                {formatDateTime(e.at)}
              </span>
            </div>
            {e.rationale && <p className="text-muted">{e.rationale}</p>}
            {Object.keys(detail).length > 0 && (
              <details className="mt-1">
                <summary className="cursor-pointer text-xs font-medium text-primary">
                  Details
                </summary>
                <pre className="mt-1 overflow-x-auto rounded bg-ground p-2 text-xs">
                  {JSON.stringify({ inputs: e.inputs, outputs: e.outputs }, null, 2)}
                </pre>
              </details>
            )}
          </li>
        );
      })}
    </ol>
  );
}
