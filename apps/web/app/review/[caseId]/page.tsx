import type { Metadata } from "next";

import { AnalystCase } from "@/components/workbench/AnalystCase";

export const metadata: Metadata = { title: "Case · DisputeIQ Workbench" };

export default function AnalystCasePage() {
  return <AnalystCase />;
}
