"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const ITEMS = [
  {
    href: "/app/home",
    label: "Home",
    icon: "M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z",
  },
  { href: "/app/cards", label: "Cards", icon: "M3 6h18v12H3zM3 10h18" },
  { href: "/app/transactions", label: "Transactions", icon: "M4 7h16M4 12h16M4 17h10" },
  { href: "/app/disputes", label: "Disputes", icon: "M12 3l9 4v5c0 5-4 8-9 9-5-1-9-4-9-9V7z" },
] as const;

/** Reads the URL to highlight the current tab. Render inside <Suspense> (see app/app/layout.tsx). */
export function BottomNav() {
  return <NavBar pathname={usePathname()} />;
}

/** The bar itself. With no pathname (fallback while the URL is unknown) no tab is highlighted. */
export function NavBar({ pathname }: { pathname: string | null }) {
  return (
    <nav
      aria-label="Main"
      className="fixed inset-x-0 bottom-0 z-10 border-t border-line bg-card pb-[env(safe-area-inset-bottom)]"
    >
      <ul className="mx-auto flex max-w-md">
        {ITEMS.map((item) => {
          const active = pathname?.startsWith(item.href) ?? false;
          return (
            <li key={item.href} className="flex-1">
              <Link
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={`flex min-h-14 flex-col items-center justify-center gap-0.5 text-xs font-medium ${
                  active ? "text-primary" : "text-muted hover:text-ink"
                }`}
              >
                <svg
                  aria-hidden="true"
                  viewBox="0 0 24 24"
                  className="h-5 w-5"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth={1.8}
                  strokeLinejoin="round"
                  strokeLinecap="round"
                >
                  <path d={item.icon} />
                </svg>
                {item.label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
