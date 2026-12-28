import type { Metadata } from "next";

import { CaseQueue } from "@/components/workbench/CaseQueue";

export const metadata: Metadata = { title: "Case queue · DisputeIQ Workbench" };

export default function ReviewPage() {
  return <CaseQueue />;
}
