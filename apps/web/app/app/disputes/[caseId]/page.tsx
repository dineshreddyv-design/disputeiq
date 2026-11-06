import type { Metadata } from "next";
import { Suspense } from "react";

import { CasePlaceholder } from "./CasePlaceholder";

export const metadata: Metadata = { title: "Track case · DisputeIQ" };

export default function CasePage() {
  return (
    <Suspense>
      <CasePlaceholder />
    </Suspense>
  );
}
