import Link from "next/link";
import type { ReactNode } from "react";

export function Placeholder({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <>
      <header className="bg-navy px-4 pb-5 pt-6 text-white">
        <h1 className="font-display text-2xl font-semibold">{title}</h1>
      </header>
      <div className="m-4 rounded-[var(--radius-card)] border border-line bg-card p-4">
        {children ?? <p className="text-muted">Coming in a later sprint.</p>}
        <Link
          href="/app/transactions"
          className="mt-4 inline-flex min-h-11 items-center font-semibold text-primary hover:underline"
        >
          ← Back to transactions
        </Link>
      </div>
    </>
  );
}
