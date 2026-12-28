"use client";

import { useEffect, useState } from "react";

import { type CaseDetail, type DisputeFormRules, fetchDisputeForm, replyToCase } from "@/lib/api";
import { acceptAttr, allowedTypesText, checkFile, toBase64 } from "@/lib/files";
import { formatBytes, formatDateTime } from "@/lib/format";

/** The bank asked for more information: show the question and let the member answer. */
export function ReplyBox({
  c,
  onReplied,
}: {
  c: CaseDetail;
  onReplied: (next: CaseDetail) => void;
}) {
  const [rules, setRules] = useState<DisputeFormRules | null>(null);
  const [message, setMessage] = useState("");
  const [files, setFiles] = useState<{ file: File; error: string | null }[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    fetchDisputeForm(controller.signal)
      .then(setRules)
      .catch(() => undefined); // the server still checks everything
    return () => controller.abort();
  }, []);

  if (!c.info_request) return null;
  const min = rules?.description_min_chars ?? 1;
  const max = rules?.description_max_chars ?? 1000;

  async function send() {
    const text = message.trim();
    if (text.length < min) return setError(`Please write at least ${min} characters`);
    if (files.some((f) => f.error)) return setError("Remove the files marked in red");
    setSending(true);
    setError(null);
    try {
      const attachments = await Promise.all(
        files.map(async ({ file }) => ({ filename: file.name, data_base64: await toBase64(file) })),
      );
      onReplied(await replyToCase(c.case_id, { message: text, attachments }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong");
    } finally {
      setSending(false);
    }
  }

  return (
    <section
      aria-labelledby="info-request-title"
      data-testid="info-request"
      className="mx-4 mt-4 rounded-[var(--radius-card)] border border-warning bg-card p-4"
    >
      <p className="text-xs font-semibold uppercase tracking-wide text-warning">Action needed</p>
      <h2 id="info-request-title" className="mt-1 font-display text-lg font-semibold">
        {c.info_request.title}
      </h2>
      <p className="mt-1">{c.info_request.message}</p>
      <p className="mt-1 text-xs text-muted">Asked {formatDateTime(c.info_request.requested_at)}</p>

      <form
        className="mt-3 space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          void send();
        }}
      >
        <label htmlFor="reply" className="block text-sm font-medium">
          Your reply
        </label>
        <textarea
          id="reply"
          rows={4}
          maxLength={max}
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          className="w-full rounded-[var(--radius-button)] border border-line bg-card px-3 py-2.5 focus-visible:outline-2 focus-visible:outline-primary"
        />
        {rules && (
          <div>
            {files.length > 0 && (
              <ul className="mb-2 space-y-1 text-sm">
                {files.map(({ file, error: fe }, i) => (
                  <li key={`${file.name}-${i}`} className="flex items-center justify-between gap-2">
                    <span className={fe ? "text-warning" : ""}>
                      {file.name} · {fe ?? formatBytes(file.size)}
                    </span>
                    <button
                      type="button"
                      onClick={() => setFiles((cur) => cur.filter((_, j) => j !== i))}
                      aria-label={`Remove ${file.name}`}
                      className="min-h-11 min-w-11 text-sm font-semibold text-primary"
                    >
                      Remove
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {files.length < rules.attachments.max_files && (
              <label className="inline-flex min-h-11 cursor-pointer items-center rounded-[var(--radius-button)] border border-dashed border-primary px-4 text-sm font-semibold text-primary has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-primary">
                Add a file ({allowedTypesText(rules.attachments)})
                <input
                  type="file"
                  className="sr-only"
                  accept={acceptAttr(rules.attachments)}
                  multiple
                  onChange={(e) => {
                    const picked = Array.from(e.target.files ?? []).map((file) => ({
                      file,
                      error: checkFile(file, rules.attachments),
                    }));
                    setFiles((cur) => [...cur, ...picked]);
                    e.target.value = "";
                  }}
                />
              </label>
            )}
          </div>
        )}
        {error && (
          <p role="alert" className="text-sm text-warning">
            {error}
          </p>
        )}
        <button
          type="submit"
          disabled={sending}
          className="inline-flex min-h-11 w-full items-center justify-center rounded-[var(--radius-button)] bg-primary px-4 font-semibold text-white disabled:opacity-60"
        >
          {sending ? "Sending…" : "Send reply"}
        </button>
      </form>
    </section>
  );
}
