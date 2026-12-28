"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { usePersona } from "@/lib/staff";

const NAV = [
  { href: "/review", label: "Case queue" },
  { href: "/ops", label: "Ops dashboard" },
];

/** Bank workbench frame: top bar, navigation and the demo sign-in check. */
export function WorkbenchShell({ children }: { children: ReactNode }) {
  const persona = usePersona();
  const pathname = usePathname();
  const staff = persona?.kind === "staff" ? persona : null;

  return (
    <div className="min-h-dvh bg-ground">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-20 focus:rounded focus:bg-card focus:p-2"
      >
        Skip to content
      </a>
      <header className="bg-navy text-white">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
          <p className="font-display text-lg font-semibold">
            DisputeIQ <span className="font-normal text-white/60">Workbench</span>
          </p>
          <nav aria-label="Workbench" className="flex gap-1">
            {NAV.map((n) => {
              const active = pathname?.startsWith(n.href) ?? false;
              return (
                <Link
                  key={n.href}
                  href={n.href}
                  aria-current={active ? "page" : undefined}
                  className={`inline-flex min-h-11 items-center rounded-[var(--radius-button)] px-3 text-sm font-medium ${
                    active ? "bg-white/15 text-white" : "text-white/75 hover:text-white"
                  }`}
                >
                  {n.label}
                </Link>
              );
            })}
          </nav>
          <div className="ml-auto flex items-center gap-3 text-sm">
            {staff && (
              <span data-testid="signed-in-as">
                {staff.name}{" "}
                <span className="text-white/60">· {staff.role === "OPS" ? "Ops" : "Analyst"}</span>
              </span>
            )}
            <Link
              href="/"
              className="inline-flex min-h-11 items-center rounded-[var(--radius-button)] px-3 font-medium text-white/80 hover:text-white"
            >
              {staff ? "Switch person" : "Sign in"}
            </Link>
          </div>
        </div>
      </header>
      <main id="main" className="mx-auto max-w-6xl px-4 py-6">
        {persona === undefined ? null : staff ? (
          children
        ) : (
          <div className="rounded-[var(--radius-card)] border border-line bg-card p-6">
            <h1 className="font-display text-xl font-semibold">Sign in to the workbench</h1>
            <p className="mt-1 text-muted">
              Pick an analyst or ops person on the demo sign-in page.
            </p>
            <Link
              href="/"
              className="mt-4 inline-flex min-h-11 items-center rounded-[var(--radius-button)] bg-primary px-4 font-semibold text-white"
            >
              Go to sign-in
            </Link>
          </div>
        )}
      </main>
    </div>
  );
}
