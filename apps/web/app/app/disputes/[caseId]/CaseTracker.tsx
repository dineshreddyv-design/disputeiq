"use client";

import { useParams, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { ScreenHeader } from "@/components/ScreenHeader";
import { StatusChip } from "@/components/StatusChip";

import { ReplyBox } from "./ReplyBox";
import { ApiError, type CaseDetail, fetchCase, withdrawCase } from "@/lib/api";
import { instrumentName, REASONS, refreshEveryMs, STATE_TEXT } from "@/lib/disputes";
import { formatDateTime, formatLongDate, formatPaise, formatShortDate } from "@/lib/format";

type State =
  { kind: "loading" } | { kind: "error"; message: string } | { kind: "ready"; c: CaseDetail };

interface Step {
  key: string;
  text: string;
  at: string;
  tone: "done" | "credit";
}

/** Timeline in plain words: each state the case entered, plus each credit that was posted. */
function timelineSteps(c: CaseDetail): Step[] {
  const steps: Step[] = [];
  c.timeline.forEach((e, i) => {
    const text = STATE_TEXT[e.state];
    if (steps.at(-1)?.text === text) return; // same wording twice in a row: show once
    steps.push({ key: `s${i}`, text, at: e.at, tone: "done" });
  });
  const where = instrumentName(c.transaction.instrument_type, c.transaction.instrument_masked_id);
  c.credits.forEach((cr, i) => {
    if (cr.status !== "POSTED" || !cr.posted_at) return;
    const what = cr.credit_type === "TAT_COMPENSATION" ? "Compensation of" : "";
    steps.push({
      key: `c${i}`,
      text: `${what} ${formatPaise(cr.amount_paise)} credited to your ${where}`.trim(),
      at: cr.posted_at,
      tone: "credit",
    });
  });
  return steps.sort((a, b) => a.at.localeCompare(b.at));
}

export function CaseTracker() {
  const { caseId } = useParams<{ caseId: string }>();
  const justFiled = useSearchParams().get("filed") === "1";
  const [state, setState] = useState<State>({ kind: "loading" });
  const [confirming, setConfirming] = useState(false);
  const [withdrawing, setWithdrawing] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const current = state.kind === "ready" ? state.c : null;
  const delay = current ? refreshEveryMs(current) : 0;

  // Load the case, then keep checking while it can still move (fast while it's being processed
  // automatically, slower while a person is working on it, never once it is closed).
  useEffect(() => {
    if (delay === null) return;
    const controller = new AbortController();
    const id = setTimeout(
      () => {
        fetchCase(caseId, controller.signal)
          .then((c) => setState({ kind: "ready", c }))
          .catch((err: unknown) => {
            if (controller.signal.aborted) return;
            // Keep showing the case if a background refresh fails; retry on the next tick.
            if (current) return setState({ kind: "ready", c: { ...current } });
            const notFound = err instanceof ApiError && err.status === 404;
            setState({
              kind: "error",
              message: notFound
                ? `We couldn't find case ${caseId}.`
                : err instanceof Error
                  ? err.message
                  : "Something went wrong",
            });
          });
      },
      current ? delay : 0,
    );
    return () => {
      clearTimeout(id);
      controller.abort();
    };
  }, [caseId, current, delay]);

  async function withdraw() {
    setWithdrawing(true);
    setActionError(null);
    try {
      setState({ kind: "ready", c: await withdrawCase(caseId) });
      setConfirming(false);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Something went wrong");
    } finally {
      setWithdrawing(false);
    }
  }

  const back = { href: "/app/disputes", label: "My disputes" };
  if (state.kind === "loading") {
    return (
      <>
        <ScreenHeader title="Track case" back={back} />
        <p className="py-8 text-center text-muted">Loading case…</p>
      </>
    );
  }
  if (state.kind === "error") {
    return (
      <>
        <ScreenHeader title="Track case" back={back} />
        <p
          role="alert"
          className="m-4 rounded-[var(--radius-card)] bg-warning-tint p-4 text-warning"
        >
          {state.message}
        </p>
      </>
    );
  }

  const c = state.c;
  const t = c.transaction;
  const steps = timelineSteps(c);
  const processing = refreshEveryMs(c) === 2_000;

  return (
    <>
      <ScreenHeader
        title="Track case"
        back={back}
        subtitle={<span data-testid="case-id">{c.case_id}</span>}
      />

      {justFiled && (
        <div
          role="status"
          className="mx-4 mt-4 rounded-[var(--radius-card)] border border-primary bg-primary-tint p-4"
        >
          <p className="font-semibold">Dispute filed</p>
          <p className="mt-1 text-sm">
            Your case number is <strong>{c.case_id}</strong>. We&apos;ll resolve it by{" "}
            <strong>{formatLongDate(c.tat_due_date)}</strong> at the latest.
          </p>
        </div>
      )}

      <section
        aria-label="Case summary"
        className="mx-4 mt-4 rounded-[var(--radius-card)] border border-line bg-card p-4"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="truncate font-medium">{t.merchant_name}</p>
            <p className="text-sm text-muted">
              {formatShortDate(t.txn_date)} ·{" "}
              {instrumentName(t.instrument_type, t.instrument_masked_id)}
            </p>
          </div>
          <StatusChip state={c.state} />
        </div>
        <dl className="mt-4 grid grid-cols-2 gap-3 text-sm">
          <div>
            <dt className="text-muted">Disputed</dt>
            <dd className="font-semibold tabular-nums">{formatPaise(c.disputed_amount_paise)}</dd>
          </div>
          <div>
            <dt className="text-muted">{c.is_open ? "Resolve by" : "Credited"}</dt>
            <dd
              className="font-semibold tabular-nums"
              data-testid={c.is_open ? "due-date" : "credited"}
            >
              {c.is_open ? formatLongDate(c.tat_due_date) : formatPaise(c.credited_amount_paise)}
            </dd>
          </div>
          <div className="col-span-2">
            <dt className="text-muted">Reason</dt>
            <dd>{REASONS[c.reason_code].label}</dd>
          </div>
        </dl>
      </section>

      <ReplyBox c={c} onReplied={(next) => setState({ kind: "ready", c: next })} />

      <Outcome c={c} />
      <LateNotice c={c} />

      <section
        aria-label="Progress"
        className="mx-4 mt-4 rounded-[var(--radius-card)] border border-line bg-card p-4"
      >
        <h2 className="font-display text-lg font-semibold">Progress</h2>
        <ol className="mt-3" data-testid="timeline">
          {steps.map((s, i) => (
            <li key={s.key} className="relative flex gap-3 pb-4 last:pb-0">
              {i < steps.length - 1 && (
                <span
                  aria-hidden="true"
                  className="absolute left-[7px] top-5 h-full w-0.5 bg-line"
                />
              )}
              <span
                aria-hidden="true"
                className={`relative mt-1 h-4 w-4 shrink-0 rounded-full border-2 ${
                  s.tone === "credit" ? "border-success bg-success" : "border-primary bg-primary"
                }`}
              />
              <div>
                <p className="font-medium" data-testid="timeline-step">
                  {s.text}
                </p>
                <p className="text-sm text-muted">{formatDateTime(s.at)}</p>
              </div>
            </li>
          ))}
        </ol>
        {processing && (
          <p className="mt-3 text-sm text-muted" aria-live="polite">
            Checking your dispute now. This page updates by itself.
          </p>
        )}
      </section>

      {(c.description || c.attachments.length > 0) && (
        <section className="mx-4 mt-4 rounded-[var(--radius-card)] border border-line bg-card p-4">
          <h2 className="font-display text-lg font-semibold">What you told us</h2>
          {c.description && <p className="mt-2 whitespace-pre-wrap break-words">{c.description}</p>}
          {c.attachments.length > 0 && (
            <ul className="mt-3 space-y-1 text-sm text-muted">
              {c.attachments.map((a, i) => (
                <li key={i}>📎 {a.filename}</li>
              ))}
            </ul>
          )}
        </section>
      )}

      {c.can_withdraw && (
        <section className="mx-4 mt-4">
          {!confirming ? (
            <button
              type="button"
              onClick={() => setConfirming(true)}
              className="inline-flex min-h-11 w-full items-center justify-center rounded-[var(--radius-button)] border border-line bg-card px-4 font-semibold text-warning hover:border-warning focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-warning"
            >
              Withdraw dispute
            </button>
          ) : (
            <div
              className="rounded-[var(--radius-card)] border border-warning bg-warning-tint p-4"
              role="group"
              aria-labelledby="withdraw-q"
            >
              <p id="withdraw-q" className="font-semibold text-warning">
                Withdraw this dispute?
              </p>
              <p className="mt-1 text-sm">
                We&apos;ll stop working on it. You can file a new dispute for this payment later.
              </p>
              {actionError && (
                <p role="alert" className="mt-2 text-sm text-warning">
                  {actionError}
                </p>
              )}
              <div className="mt-3 flex gap-3">
                <button
                  type="button"
                  onClick={() => setConfirming(false)}
                  disabled={withdrawing}
                  className="inline-flex min-h-11 flex-1 items-center justify-center rounded-[var(--radius-button)] border border-line bg-card px-4 font-semibold"
                >
                  Keep it
                </button>
                <button
                  type="button"
                  onClick={withdraw}
                  disabled={withdrawing}
                  className="inline-flex min-h-11 flex-1 items-center justify-center rounded-[var(--radius-button)] bg-warning px-4 font-semibold text-white disabled:opacity-60"
                >
                  {withdrawing ? "Withdrawing…" : "Yes, withdraw"}
                </button>
              </div>
            </div>
          )}
        </section>
      )}
    </>
  );
}

/** Says plainly when the bank is late, and what the member gets for it. */
function LateNotice({ c }: { c: CaseDetail }) {
  const comp = c.compensation;
  if (!c.overdue && !comp) return null;
  const days = comp ? `${comp.late_days} day${comp.late_days === 1 ? "" : "s"}` : "";
  const amount = comp ? formatPaise(comp.amount_paise) : "";
  const text = !comp
    ? "We're sorry. We're still working on your case."
    : comp.status === "ACCRUING"
      ? `We're sorry. Your case is ${days} late. If we approve it, you'll also get compensation: ${amount} so far. You don't need to ask.`
      : comp.status === "ON_ITS_WAY"
        ? `We resolved your case ${days} late. ${amount} compensation is on its way. You don't need to do anything.`
        : `We resolved your case ${days} late, so we also credited ${amount} compensation.`;
  return (
    <section
      data-testid="late-notice"
      className={`mx-4 mt-4 rounded-[var(--radius-card)] border p-4 ${
        c.overdue ? "border-warning bg-warning-tint" : "border-line bg-card"
      }`}
    >
      <p className={`font-semibold ${c.overdue ? "text-warning" : ""}`}>
        {c.overdue ? "This is taking longer than we promised" : "Compensation for the delay"}
      </p>
      <p className="mt-1 text-sm">{text}</p>
    </section>
  );
}

function Outcome({ c }: { c: CaseDetail }) {
  if (c.state === "APPROVED" || (c.state === "CLOSED" && c.credited_amount_paise > 0)) {
    const where = instrumentName(c.transaction.instrument_type, c.transaction.instrument_masked_id);
    const pending = c.credits.some((cr) => cr.status === "PENDING");
    return (
      <section
        data-testid="outcome"
        className="mx-4 mt-4 rounded-[var(--radius-card)] border border-success bg-success-tint p-4 text-success"
      >
        <p className="font-semibold">Resolved in your favour</p>
        <p className="mt-1 text-sm text-ink">
          {c.credited_amount_paise > 0
            ? `${formatPaise(c.credited_amount_paise)} has been credited to your ${where}.`
            : "Your credit is on its way."}
          {pending && " Part of the credit is still being posted."}
        </p>
      </section>
    );
  }
  if (c.state === "DECLINED") {
    return (
      <section
        data-testid="outcome"
        className="mx-4 mt-4 rounded-[var(--radius-card)] bg-warning-tint p-4 text-warning"
      >
        <p className="font-semibold">We couldn&apos;t approve this dispute</p>
        <p className="mt-1 text-sm text-ink">
          {c.decline_reason ?? "A specialist reviewed your case."}
        </p>
      </section>
    );
  }
  if (c.state === "WITHDRAWN") {
    return (
      <section data-testid="outcome" className="mx-4 mt-4 rounded-[var(--radius-card)] bg-line p-4">
        <p className="font-semibold">You withdrew this dispute</p>
        <p className="mt-1 text-sm text-muted">You can file a new one from your transactions.</p>
      </section>
    );
  }
  return null;
}
