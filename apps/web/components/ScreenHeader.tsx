import Link from "next/link";
import type { ReactNode } from "react";

/** Navy screen header with an optional back link (customer pages). */
export function ScreenHeader({
  title,
  subtitle,
  back,
}: {
  title: string;
  subtitle?: ReactNode;
  back?: { href: string; label: string };
}) {
  return (
    <header className="bg-navy px-4 pb-5 pt-4 text-white">
      {back && (
        <Link
          href={back.href}
          className="-ml-2 inline-flex min-h-11 items-center rounded-[var(--radius-button)] px-2 text-sm text-white/80 hover:text-white focus-visible:outline-2 focus-visible:outline-primary-tint"
        >
          ← {back.label}
        </Link>
      )}
      <h1 className={`font-display text-2xl font-semibold ${back ? "mt-1" : "mt-2"}`}>{title}</h1>
      {subtitle && <div className="mt-1 text-sm text-white/70">{subtitle}</div>}
    </header>
  );
}
