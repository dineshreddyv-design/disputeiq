import { Suspense } from "react";

import { WorkbenchShell } from "@/components/workbench/WorkbenchShell";

export default function WorkbenchLayout({ children }: { children: React.ReactNode }) {
  return (
    <Suspense>
      <WorkbenchShell>{children}</WorkbenchShell>
    </Suspense>
  );
}
