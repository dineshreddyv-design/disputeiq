"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { fetchWorkbenchOptions, type StaffOption } from "@/lib/review";
import { type Persona, setPersona, usePersona } from "@/lib/staff";

interface Choice {
  key: string;
  title: string;
  who: string;
  what: string;
  persona: Persona;
  href: string;
}

function choices(staff: StaffOption[]): Choice[] {
  const analysts = staff.filter((s) => s.role === "ANALYST");
  const ops = staff.find((s) => s.role === "OPS");
  const asStaff = (s: StaffOption): Persona => ({ kind: "staff", ...s });
  const list: Choice[] = [
    {
      key: "customer",
      title: "Customer",
      who: "Rahul M.",
      what: "See transactions, file and track disputes",
      persona: { kind: "customer" },
      href: "/app/transactions",
    },
    {
      key: "customer-2",
      title: "Second customer",
      who: "Priya S.",
      what: "Two disputes the bank resolved late, with compensation",
      persona: { kind: "customer", memberId: 2 },
      href: "/app/disputes",
    },
  ];
  analysts.slice(0, 2).forEach((a, i) =>
    list.push({
      key: a.id,
      title: i === 0 ? "Analyst" : "Second analyst",
      who: a.name,
      what:
        i === 0
          ? "Work the case queue and decide disputes"
          : "Confirm or send back another analyst's decision",
      persona: asStaff(a),
      href: "/review",
    }),
  );
  if (ops)
    list.push({
      key: ops.id,
      title: "Ops",
      who: ops.name,
      what: "Volumes, deadlines and the auto-credit budget",
      persona: asStaff(ops),
      href: "/ops",
    });
  return list;
}

export function SignIn() {
  const router = useRouter();
  const current = usePersona();
  const [staff, setStaff] = useState<StaffOption[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetchWorkbenchOptions(controller.signal)
      .then((o) => setStaff(o.staff))
      .catch((err: unknown) => {
        if (!controller.signal.aborted)
          setError(err instanceof Error ? err.message : "Something went wrong");
      });
    return () => controller.abort();
  }, []);

  const currentKey =
    current?.kind === "staff"
      ? current.id
      : current?.kind === "customer"
        ? current.memberId === 2
          ? "customer-2"
          : "customer"
        : null;

  return (
    <main className="mx-auto min-h-dvh max-w-3xl px-4 py-10">
      <p className="font-display text-sm font-semibold uppercase tracking-wide text-primary">
        DisputeIQ demo
      </p>
      <h1 className="mt-1 font-display text-3xl font-semibold">Who are you today?</h1>
      <p className="mt-2 text-muted">
        Demo sign-in only: pick a person to see their screens. All people, cards and payments are
        synthetic and every bank system is a mock.
      </p>
      {error && (
        <p
          role="alert"
          className="mt-6 rounded-[var(--radius-card)] bg-warning-tint p-4 text-warning"
        >
          {error}. Is the API running? (<code>.\scripts\up.ps1</code>)
        </p>
      )}
      {!staff && !error && <p className="mt-6 text-muted">Loading…</p>}
      {staff && (
        <ul className="mt-6 grid gap-3 sm:grid-cols-2">
          {choices(staff).map((c) => (
            <li key={c.key}>
              <button
                type="button"
                onClick={() => {
                  setPersona(c.persona);
                  router.push(c.href);
                }}
                className={`flex min-h-24 w-full flex-col items-start rounded-[var(--radius-card)] border bg-card p-4 text-left hover:border-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary ${
                  currentKey === c.key ? "border-primary" : "border-line"
                }`}
              >
                <span className="font-display text-lg font-semibold">{c.title}</span>
                <span className="text-sm font-medium">{c.who}</span>
                <span className="mt-1 text-sm text-muted">{c.what}</span>
                {currentKey === c.key && (
                  <span className="mt-2 text-xs font-semibold text-primary">Signed in</span>
                )}
              </button>
            </li>
          ))}
        </ul>
      )}
    </main>
  );
}
