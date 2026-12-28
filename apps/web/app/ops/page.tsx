import type { Metadata } from "next";

import { OpsDashboard } from "@/components/workbench/OpsDashboard";

export const metadata: Metadata = { title: "Ops dashboard · DisputeIQ Workbench" };

export default function OpsPage() {
  return <OpsDashboard />;
}
