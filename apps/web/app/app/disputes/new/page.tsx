import type { Metadata } from "next";
import { Suspense } from "react";

import { NewDisputeForm } from "./NewDisputeForm";

export const metadata: Metadata = { title: "File a dispute · DisputeIQ" };

export default function NewDisputePage() {
  return (
    <Suspense>
      <NewDisputeForm />
    </Suspense>
  );
}
