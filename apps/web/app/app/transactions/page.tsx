import type { Metadata } from "next";

import { TransactionsScreen } from "@/components/TransactionsScreen";

export const metadata: Metadata = { title: "Transactions · DisputeIQ" };

export default function TransactionsPage() {
  return <TransactionsScreen />;
}
