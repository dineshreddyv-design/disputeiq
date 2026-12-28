"use client";

import { useState } from "react";

import { formatPaise } from "@/lib/format";
import {
  confirmProposal,
  decideCase,
  type DecisionResult,
  requestInfo,
  type ReviewCase,
  sendBackProposal,
  type WorkbenchOptions,
} from "@/lib/review";

const button =
  "inline-flex min-h-11 w-full items-center justify-center rounded-[var(--radius-button)] px-4 font-semibold disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary";
const field =
  "w-full rounded-[var(--radius-button)] border border-line bg-card px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-primary";

export function DecisionPanel({
  c,
  options,
  staffName,
  onChange,
}: {
  c: ReviewCase;
  options: WorkbenchOptions;
  staffName: (id: string) => string;
  onChange: (next: ReviewCase) => void;
}) {
  const [decision, setDecision] = useState<"APPROVE" | "DECLINE">("APPROVE");
  const [declineReason, setDeclineReason] = useState("");
  const [note, setNote] = useState("");
  const [template, setTemplate] = useState(options.info_request_templates[0]?.id ?? "");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const a = c.actions;
  const p = c.proposal;
  const remaining = c.disputed_amount_paise - c.credited_amount_paise;

  async function run(action: () => Promise<DecisionResult>) {
    setBusy(true);
    setMessage(null);
    try {
      const result = await action();
      onChange(result.case);
      setMessage({ tone: "ok", text: result.message });
      setNote("");
    } catch (err) {
      setMessage({
        tone: "error",
        text: err instanceof Error ? err.message : "Something went wrong",
      });
    } finally {
      setBusy(false);
    }
  }

  const declineLabel = (id: string | null) =>
    options.decline_reasons.find((r) => r.id === id)?.label ?? id ?? "";
  const verb = a.needs_two_analysts ? "Propose" : decision === "APPROVE" ? "Approve" : "Decline";
  const submitText =
    decision === "APPROVE"
      ? `${verb === "Propose" ? "Propose approval" : `Approve and credit ${formatPaise(remaining)}`}`
      : verb === "Propose"
        ? "Propose decline"
        : "Decline";
  const chosenTemplate = options.info_request_templates.find((t) => t.id === template);

  return (
    <section
      aria-label="Decision"
      className="rounded-[var(--radius-card)] border border-line bg-card p-4"
      data-testid="decision-panel"
    >
      <h2 className="font-display text-lg font-semibold">Decision</h2>
      {a.needs_two_analysts && (
        <p className="mt-1 text-sm text-muted">
          Maker-checker: this case needs two different analysts.
        </p>
      )}

      {message && (
        <p
          role={message.tone === "error" ? "alert" : "status"}
          className={`mt-3 rounded-[var(--radius-button)] p-3 text-sm ${
            message.tone === "error"
              ? "bg-warning-tint text-warning"
              : "bg-success-tint text-success"
          }`}
        >
          {message.text}
        </p>
      )}

      {a.blocked_reason && (
        <p
          className="mt-3 rounded-[var(--radius-button)] bg-ground p-3 text-sm"
          data-testid="blocked-reason"
        >
          {a.blocked_reason}
        </p>
      )}

      {p && (
        <div
          className="mt-3 rounded-[var(--radius-button)] border border-primary bg-primary-tint p-3 text-sm"
          data-testid="proposal"
        >
          <p className="font-semibold">
            {staffName(p.proposed_by)} proposed: {p.decision === "APPROVE" ? "approve" : "decline"}
          </p>
          {p.decline_reason && <p>{declineLabel(p.decline_reason)}</p>}
          {p.note && <p className="mt-1 text-muted">“{p.note}”</p>}
        </div>
      )}

      {(a.can_confirm || a.can_send_back) && (
        <div className="mt-3 space-y-2">
          <label className="block text-sm font-medium" htmlFor="checker-note">
            Note <span className="font-normal text-muted">(optional)</span>
          </label>
          <textarea
            id="checker-note"
            rows={2}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            className={field}
          />
          {a.can_confirm && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void run(() => confirmProposal(c.case_id, note || undefined))}
              className={`${button} bg-primary text-white hover:bg-primary/90`}
            >
              {p?.decision === "APPROVE"
                ? `Confirm and credit ${formatPaise(remaining)}`
                : "Confirm decline"}
            </button>
          )}
          {a.can_send_back && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void run(() => sendBackProposal(c.case_id, note || undefined))}
              className={`${button} border border-line bg-card hover:border-primary`}
            >
              {a.can_confirm ? "Send back" : "Withdraw my proposal"}
            </button>
          )}
        </div>
      )}

      {a.can_decide && (
        <form
          className="mt-3 space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (decision === "DECLINE" && !declineReason) {
              setMessage({ tone: "error", text: "Choose a reason for the decline." });
              return;
            }
            void run(() =>
              decideCase(c.case_id, {
                decision,
                decline_reason: decision === "DECLINE" ? declineReason : undefined,
                note: note || undefined,
              }),
            );
          }}
        >
          <fieldset>
            <legend className="sr-only">Outcome</legend>
            <div className="grid grid-cols-2 gap-2">
              {(["APPROVE", "DECLINE"] as const).map((d) => (
                <label
                  key={d}
                  className={`flex min-h-11 cursor-pointer items-center justify-center gap-2 rounded-[var(--radius-button)] border text-sm font-semibold has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-primary ${
                    decision === d ? "border-primary bg-primary-tint text-primary" : "border-line"
                  }`}
                >
                  <input
                    type="radio"
                    name="decision"
                    className="sr-only"
                    checked={decision === d}
                    onChange={() => setDecision(d)}
                  />
                  {d === "APPROVE" ? "Approve" : "Decline"}
                </label>
              ))}
            </div>
          </fieldset>
          {decision === "DECLINE" && (
            <label className="block text-sm">
              <span className="font-medium">Reason (the customer sees a plain version)</span>
              <select
                value={declineReason}
                onChange={(e) => setDeclineReason(e.target.value)}
                className={`mt-1 min-h-11 ${field}`}
              >
                <option value="">Choose a reason</option>
                {options.decline_reasons.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.label}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label className="block text-sm">
            <span className="font-medium">
              Note for the audit log <span className="font-normal text-muted">(optional)</span>
            </span>
            <textarea
              rows={3}
              value={note}
              onChange={(e) => setNote(e.target.value)}
              className={`mt-1 ${field}`}
            />
          </label>
          <button
            type="submit"
            disabled={busy}
            className={`${button} ${
              decision === "APPROVE"
                ? "bg-primary text-white hover:bg-primary/90"
                : "bg-warning text-white"
            }`}
          >
            {busy ? "Working…" : submitText}
          </button>
          {decision === "APPROVE" && !a.needs_two_analysts && (
            <p className="text-xs text-muted">
              Payments re-checks the rules before any money moves and may refuse.
            </p>
          )}
        </form>
      )}

      {a.can_request_info && (
        <div className="mt-5 border-t border-line pt-4">
          <h3 className="font-semibold">Ask the customer</h3>
          <p className="text-xs text-muted">
            Templates only · {a.info_requests_left} of {options.max_info_requests_per_case} left
          </p>
          <label className="mt-2 block text-sm">
            <span className="sr-only">Message template</span>
            <select
              value={template}
              onChange={(e) => setTemplate(e.target.value)}
              className={`min-h-11 ${field}`}
            >
              {options.info_request_templates.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.title}
                </option>
              ))}
            </select>
          </label>
          {chosenTemplate && <p className="mt-2 text-sm text-muted">“{chosenTemplate.message}”</p>}
          <button
            type="button"
            disabled={busy || !template}
            onClick={() => void run(() => requestInfo(c.case_id, template))}
            className={`${button} mt-2 border border-line bg-card hover:border-primary`}
          >
            Send to customer
          </button>
        </div>
      )}
    </section>
  );
}
