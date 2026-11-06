"use client";

import { useParams } from "next/navigation";

import { Placeholder } from "@/components/Placeholder";

export function CasePlaceholder() {
  const { caseId } = useParams<{ caseId: string }>();
  return (
    <Placeholder title="Track case">
      <p>
        Case <strong>{caseId}</strong>
      </p>
      <p className="mt-2 text-muted">Case tracking arrives in a later sprint.</p>
    </Placeholder>
  );
}
