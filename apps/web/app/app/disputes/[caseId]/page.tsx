import type { Metadata } from "next";
import { Suspense } from "react";

import { CaseTracker } from "./CaseTracker";

export const metadata: Metadata = { title: "Track case · DisputeIQ" };

export default function CasePage() {
  return (
    <Suspense>
      <CaseTracker />
    </Suspense>
  );
}
