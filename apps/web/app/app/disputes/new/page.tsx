import type { Metadata } from "next";
import { Suspense } from "react";

import { NewDisputePlaceholder } from "./NewDisputePlaceholder";

export const metadata: Metadata = { title: "File a dispute · DisputeIQ" };

export default function NewDisputePage() {
  return (
    <Suspense>
      <NewDisputePlaceholder />
    </Suspense>
  );
}
