"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { ScreenHeader } from "@/components/ScreenHeader";
import {
  ApiError,
  type DisputeFormRules,
  fetchDisputeForm,
  fetchTransaction,
  type ReasonCode,
  submitDispute,
  type Transaction,
} from "@/lib/api";
import { instrumentName, REASONS } from "@/lib/disputes";
import {
  formatBytes,
  formatPaise,
  formatShortDate,
  maskCardNumbers,
  parseRupeesToPaise,
} from "@/lib/format";

type Step = "reason" | "details" | "review";
const STEPS: Step[] = ["reason", "details", "review"];
const STEP_TITLE: Record<Step, string> = {
  reason: "What went wrong?",
  details: "Tell us what happened",
  review: "Check and submit",
};

const TYPE_LABEL: Record<string, string> = {
  "application/pdf": "PDF",
  "image/png": "PNG",
  "image/jpeg": "JPEG",
};
const TYPE_EXTENSIONS: Record<string, string[]> = {
  "application/pdf": [".pdf"],
  "image/png": [".png"],
  "image/jpeg": [".jpg", ".jpeg"],
};

type Loaded =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "ready"; txn: Transaction; rules: DisputeFormRules };

interface PickedFile {
  file: File;
  error: string | null;
}

const fieldClass =
  "w-full rounded-[var(--radius-button)] border border-line bg-card px-3 py-2.5 text-ink focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-primary";
const primaryButton =
  "inline-flex min-h-11 flex-1 items-center justify-center rounded-[var(--radius-button)] bg-primary px-4 font-semibold text-white hover:bg-primary/90 disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary";
const secondaryButton =
  "inline-flex min-h-11 items-center justify-center rounded-[var(--radius-button)] border border-line bg-card px-4 font-semibold text-ink hover:border-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary";

function checkFile(file: File, rules: DisputeFormRules["attachments"]): string | null {
  const name = file.name.toLowerCase();
  const typeOk = rules.allowed_types.some(
    (t) => file.type === t || (TYPE_EXTENSIONS[t] ?? []).some((ext) => name.endsWith(ext)),
  );
  if (!typeOk) {
    return `Use a ${rules.allowed_types.map((t) => TYPE_LABEL[t] ?? t).join(", ")} file`;
  }
  if (file.size === 0) return "This file is empty";
  if (file.size > rules.max_bytes_per_file) {
    return `Larger than ${formatBytes(rules.max_bytes_per_file)}`;
  }
  return null;
}

function toBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1] ?? "");
    reader.onerror = () => reject(new Error(`Could not read ${file.name}`));
    reader.readAsDataURL(file);
  });
}

export function NewDisputeForm() {
  const router = useRouter();
  const txnParam = useSearchParams().get("txn");
  const txnId = txnParam && /^\d+$/.test(txnParam) ? Number(txnParam) : null;

  const [loaded, setLoaded] = useState<Loaded>({ kind: "loading" });
  const [step, setStep] = useState<Step>("reason");
  const [reason, setReason] = useState<ReasonCode | null>(null);
  const [description, setDescription] = useState("");
  const [partial, setPartial] = useState(false);
  const [amountText, setAmountText] = useState("");
  const [files, setFiles] = useState<PickedFile[]>([]);
  const [showErrors, setShowErrors] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  // One key per filing: a retry after a network error can never create a second case.
  const [idempotencyKey] = useState(() => crypto.randomUUID());

  useEffect(() => {
    if (txnId === null) return;
    const controller = new AbortController();
    Promise.all([fetchTransaction(txnId, controller.signal), fetchDisputeForm(controller.signal)])
      .then(([txn, rules]) => setLoaded({ kind: "ready", txn, rules }))
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        const notFound = err instanceof ApiError && err.status === 404;
        setLoaded({
          kind: "error",
          message: notFound
            ? "We couldn't find this transaction."
            : err instanceof Error
              ? err.message
              : "Something went wrong",
        });
      });
    return () => controller.abort();
  }, [txnId]);

  const back = { href: "/app/transactions", label: "Transactions" };

  if (txnId === null) {
    return <Problem back={back} message="Pick a transaction to dispute from your list." />;
  }
  if (loaded.kind === "loading") {
    return (
      <>
        <ScreenHeader title="File a dispute" back={back} />
        <p className="py-8 text-center text-muted">Loading…</p>
      </>
    );
  }
  if (loaded.kind === "error") return <Problem back={back} message={loaded.message} />;

  const { txn, rules } = loaded;
  const eligibility = txn.dispute_eligibility;
  if (eligibility.status !== "ELIGIBLE") {
    return (
      <>
        <ScreenHeader title="File a dispute" back={back} />
        <TxnSummary txn={txn} />
        <div className="mx-4 mt-4 rounded-[var(--radius-card)] bg-warning-tint p-4 text-warning">
          {eligibility.status === "DISPUTE_OPEN" && eligibility.case_id ? (
            <>
              This payment already has an open dispute.{" "}
              <Link
                className="font-semibold underline"
                href={`/app/disputes/${eligibility.case_id}`}
              >
                Track case {eligibility.case_id}
              </Link>
            </>
          ) : eligibility.status === "REFUNDED" ? (
            "This payment has already been refunded."
          ) : eligibility.status === "TOO_OLD" ? (
            "This payment is too old to dispute."
          ) : (
            "This payment hasn't settled yet. You can dispute it once it does."
          )}
        </div>
      </>
    );
  }

  const trimmed = description.trim();
  const descriptionError =
    trimmed.length < rules.description_min_chars
      ? `Please write at least ${rules.description_min_chars} characters`
      : trimmed.length > rules.description_max_chars
        ? `Please keep it under ${rules.description_max_chars} characters`
        : null;
  const allowPartial = reason === "DUPLICATE_OR_WRONG_AMOUNT";
  const usePartial = allowPartial && partial;
  const partialPaise = usePartial ? parseRupeesToPaise(amountText) : null;
  const amountError = !usePartial
    ? null
    : partialPaise === null
      ? "Enter an amount such as 500 or 499.50"
      : partialPaise > txn.amount_paise
        ? `Can't be more than the payment (${formatPaise(txn.amount_paise)})`
        : null;
  const fileError =
    files.length > rules.attachments.max_files
      ? `You can attach up to ${rules.attachments.max_files} files`
      : files.some((f) => f.error)
        ? "Remove the files marked in red"
        : null;
  const detailsValid = !descriptionError && !amountError && !fileError;
  const disputedPaise = usePartial && partialPaise ? partialPaise : txn.amount_paise;
  const stepIndex = STEPS.indexOf(step);

  function next() {
    if (step === "reason") {
      if (!reason) return setShowErrors(true);
      setShowErrors(false);
      setStep("details");
    } else if (step === "details") {
      if (!detailsValid) return setShowErrors(true);
      setShowErrors(false);
      setStep("review");
    }
  }

  function addFiles(list: FileList | null) {
    if (!list) return;
    const picked = Array.from(list).map((file) => ({
      file,
      error: checkFile(file, rules.attachments),
    }));
    setFiles((current) => [...current, ...picked]);
  }

  async function submit() {
    if (!reason || submitting) return;
    setSubmitting(true);
    setSubmitError(null);
    try {
      const attachments = await Promise.all(
        files.map(async ({ file }) => ({ filename: file.name, data_base64: await toBase64(file) })),
      );
      const created = await submitDispute({
        transaction_id: txn.id,
        reason_code: reason,
        description: trimmed,
        idempotency_key: idempotencyKey,
        disputed_amount_paise: usePartial ? disputedPaise : undefined,
        attachments,
      });
      router.replace(`/app/disputes/${created.case_id}?filed=1`);
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : "Something went wrong");
      setSubmitting(false);
    }
  }

  return (
    <>
      <ScreenHeader
        title="File a dispute"
        back={back}
        subtitle={`Step ${stepIndex + 1} of ${STEPS.length} · ${STEP_TITLE[step]}`}
      />
      <TxnSummary txn={txn} />

      <form
        className="px-4 pt-4"
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          if (step === "review") void submit();
          else next();
        }}
      >
        {step === "reason" && (
          <fieldset aria-describedby={showErrors && !reason ? "reason-error" : undefined}>
            <legend className="font-display text-lg font-semibold">{STEP_TITLE.reason}</legend>
            <div className="mt-3 space-y-2">
              {rules.reason_codes.map((code) => (
                <label
                  key={code}
                  className={`flex min-h-11 cursor-pointer gap-3 rounded-[var(--radius-card)] border bg-card p-3 has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-primary ${
                    reason === code ? "border-primary bg-primary-tint" : "border-line"
                  }`}
                >
                  <input
                    type="radio"
                    name="reason"
                    value={code}
                    checked={reason === code}
                    onChange={() => setReason(code)}
                    className="mt-1 h-4 w-4 accent-primary"
                  />
                  <span>
                    <span className="block font-medium">{REASONS[code].label}</span>
                    <span className="block text-sm text-muted">{REASONS[code].hint}</span>
                  </span>
                </label>
              ))}
            </div>
            {showErrors && !reason && (
              <p id="reason-error" role="alert" className="mt-2 text-sm text-warning">
                Choose the reason that fits best
              </p>
            )}
          </fieldset>
        )}

        {step === "details" && reason && (
          <div className="space-y-5">
            <div>
              <label htmlFor="description" className="font-display text-lg font-semibold">
                {STEP_TITLE.details}
              </label>
              <p id="description-hint" className="text-sm text-muted">
                {REASONS[reason].label}. Include dates and anything the merchant told you.
              </p>
              <textarea
                id="description"
                rows={5}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                maxLength={rules.description_max_chars}
                aria-invalid={showErrors && !!descriptionError}
                aria-describedby={`description-hint description-count${
                  showErrors && descriptionError ? " description-error" : ""
                }`}
                className={`mt-2 ${fieldClass}`}
              />
              <div className="mt-1 flex justify-between gap-2 text-sm">
                <span
                  id="description-error"
                  role={showErrors ? "alert" : undefined}
                  className="text-warning"
                >
                  {showErrors && descriptionError}
                </span>
                <span id="description-count" className="shrink-0 text-muted">
                  {trimmed.length}/{rules.description_max_chars}
                </span>
              </div>
            </div>

            {allowPartial && (
              <fieldset>
                <legend className="font-medium">How much are you disputing?</legend>
                <div className="mt-2 flex gap-2">
                  {[false, true].map((isPartial) => (
                    <label
                      key={String(isPartial)}
                      className={`flex min-h-11 flex-1 cursor-pointer items-center gap-2 rounded-[var(--radius-button)] border bg-card px-3 has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-primary ${
                        partial === isPartial ? "border-primary bg-primary-tint" : "border-line"
                      }`}
                    >
                      <input
                        type="radio"
                        name="amount-choice"
                        checked={partial === isPartial}
                        onChange={() => setPartial(isPartial)}
                        className="accent-primary"
                      />
                      {isPartial ? "Part of it" : `All ${formatPaise(txn.amount_paise)}`}
                    </label>
                  ))}
                </div>
                {partial && (
                  <div className="mt-3">
                    <label htmlFor="amount" className="text-sm font-medium">
                      Amount in ₹
                    </label>
                    <input
                      id="amount"
                      inputMode="decimal"
                      value={amountText}
                      onChange={(e) => setAmountText(e.target.value)}
                      aria-invalid={showErrors && !!amountError}
                      aria-describedby="amount-error"
                      className={`mt-1 min-h-11 ${fieldClass}`}
                      placeholder="e.g. 649"
                    />
                    <p id="amount-error" className="mt-1 text-sm text-warning">
                      {showErrors && amountError}
                    </p>
                  </div>
                )}
              </fieldset>
            )}

            <div>
              <p className="font-medium" id="files-label">
                Supporting files <span className="font-normal text-muted">(optional)</span>
              </p>
              <p className="text-sm text-muted" id="files-hint">
                Receipts, screenshots or emails. Up to {rules.attachments.max_files} files,{" "}
                {rules.attachments.allowed_types.map((t) => TYPE_LABEL[t] ?? t).join(", ")}, max{" "}
                {formatBytes(rules.attachments.max_bytes_per_file)} each.
              </p>
              {files.length > 0 && (
                <ul className="mt-2 space-y-2" data-testid="file-list">
                  {files.map(({ file, error }, i) => (
                    <li
                      key={`${file.name}-${i}`}
                      className={`flex items-center gap-2 rounded-[var(--radius-button)] border bg-card px-3 py-2 ${
                        error ? "border-warning" : "border-line"
                      }`}
                    >
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-sm font-medium">{file.name}</span>
                        <span className={`block text-xs ${error ? "text-warning" : "text-muted"}`}>
                          {error ?? formatBytes(file.size)}
                        </span>
                      </span>
                      <button
                        type="button"
                        onClick={() => setFiles((c) => c.filter((_, j) => j !== i))}
                        aria-label={`Remove ${file.name}`}
                        className="min-h-11 min-w-11 rounded-[var(--radius-button)] text-sm font-semibold text-primary hover:bg-primary-tint"
                      >
                        Remove
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              {files.length < rules.attachments.max_files && (
                <label className="mt-2 inline-flex min-h-11 cursor-pointer items-center rounded-[var(--radius-button)] border border-dashed border-primary px-4 text-sm font-semibold text-primary hover:bg-primary-tint has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-primary">
                  Add a file
                  <input
                    type="file"
                    className="sr-only"
                    aria-describedby="files-hint"
                    accept={rules.attachments.allowed_types
                      .flatMap((t) => [t, ...(TYPE_EXTENSIONS[t] ?? [])])
                      .join(",")}
                    multiple
                    onChange={(e) => {
                      addFiles(e.target.files);
                      e.target.value = "";
                    }}
                  />
                </label>
              )}
              {showErrors && fileError && (
                <p role="alert" className="mt-2 text-sm text-warning">
                  {fileError}
                </p>
              )}
            </div>
          </div>
        )}

        {step === "review" && reason && (
          <div>
            <h2 className="font-display text-lg font-semibold">{STEP_TITLE.review}</h2>
            <dl className="mt-3 divide-y divide-line rounded-[var(--radius-card)] border border-line bg-card">
              <ReviewRow label="Reason" value={REASONS[reason].label} />
              <ReviewRow label="Amount disputed" value={formatPaise(disputedPaise)} />
              <ReviewRow label="What happened" value={maskCardNumbers(trimmed)} />
              <ReviewRow
                label="Files"
                value={files.length ? files.map((f) => f.file.name).join(", ") : "None"}
              />
            </dl>
            <p className="mt-3 text-sm text-muted">
              We&apos;ll check this against your account straight away. Many disputes are settled
              within minutes; you can follow progress and withdraw at any time while it&apos;s open.
            </p>
            {submitError && (
              <p
                role="alert"
                className="mt-3 rounded-[var(--radius-card)] bg-warning-tint p-3 text-warning"
              >
                {submitError}. You can try again: it won&apos;t create a second dispute.
              </p>
            )}
          </div>
        )}

        <div className="mt-6 flex gap-3">
          {stepIndex > 0 && (
            <button
              type="button"
              className={secondaryButton}
              disabled={submitting}
              onClick={() => {
                setShowErrors(false);
                setStep(STEPS[stepIndex - 1]);
              }}
            >
              Back
            </button>
          )}
          <button type="submit" className={primaryButton} disabled={submitting}>
            {step === "review" ? (submitting ? "Submitting…" : "Submit dispute") : "Continue"}
          </button>
        </div>
      </form>
    </>
  );
}

function TxnSummary({ txn }: { txn: Transaction }) {
  return (
    <section
      aria-label="Transaction"
      data-testid="txn-summary"
      className="mx-4 mt-4 flex items-center gap-3 rounded-[var(--radius-card)] border border-line bg-card p-4"
    >
      <span
        aria-hidden="true"
        className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary-tint font-display font-semibold text-primary"
      >
        {txn.merchant.name.charAt(0)}
      </span>
      <div className="min-w-0 flex-1">
        <p className="truncate font-medium">{txn.merchant.name}</p>
        <p className="truncate text-sm text-muted">
          {formatShortDate(txn.txn_date)} ·{" "}
          {instrumentName(txn.instrument.type, txn.instrument.masked_id)}
        </p>
      </div>
      <p className="font-semibold tabular-nums">{formatPaise(txn.amount_paise)}</p>
    </section>
  );
}

function ReviewRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="px-4 py-3">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="mt-0.5 whitespace-pre-wrap break-words">{value}</dd>
    </div>
  );
}

function Problem({ back, message }: { back: { href: string; label: string }; message: string }) {
  return (
    <>
      <ScreenHeader title="File a dispute" back={back} />
      <p role="alert" className="m-4 rounded-[var(--radius-card)] bg-warning-tint p-4 text-warning">
        {message}
      </p>
    </>
  );
}
