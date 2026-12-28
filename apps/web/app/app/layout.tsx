import { Suspense } from "react";

import { BottomNav, NavBar } from "@/components/BottomNav";

/** Customer area: mobile-first column with the bottom navigation. */
export default function CustomerLayout({ children }: LayoutProps<"/app">) {
  return (
    <>
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-20 focus:rounded focus:bg-card focus:p-2"
      >
        Skip to content
      </a>
      <main id="main" className="mx-auto min-h-dvh max-w-md bg-ground pb-24">
        {children}
      </main>
      <Suspense fallback={<NavBar pathname={null} />}>
        <BottomNav />
      </Suspense>
    </>
  );
}
