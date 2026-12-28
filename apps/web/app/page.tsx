import type { Metadata } from "next";

import { SignIn } from "@/components/workbench/SignIn";

export const metadata: Metadata = { title: "Sign in · DisputeIQ" };

export default function Home() {
  return <SignIn />;
}
