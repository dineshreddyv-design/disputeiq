import type { Metadata } from "next";

import { DisputesList } from "./DisputesList";

export const metadata: Metadata = { title: "My disputes · DisputeIQ" };

export default function DisputesPage() {
  return <DisputesList />;
}
