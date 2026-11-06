"use client";

import { useSearchParams } from "next/navigation";

import { Placeholder } from "@/components/Placeholder";

export function NewDisputePlaceholder() {
  const txn = useSearchParams().get("txn");
  return (
    <Placeholder title="File a dispute">
      <p>
        Transaction <strong data-testid="dispute-txn-id">{txn ?? "not selected"}</strong>
      </p>
      <p className="mt-2 text-muted">The dispute form arrives in Sprint 2.</p>
    </Placeholder>
  );
}
