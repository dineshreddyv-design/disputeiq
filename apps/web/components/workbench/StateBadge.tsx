import type { CaseState } from "@/lib/api";
import { STATE_LABEL } from "@/lib/labels";

const TONE: Partial<Record<CaseState, string>> = {
  DECISION_PENDING: "bg-primary-tint text-primary",
  AWAITING_CUSTOMER: "bg-warning-tint text-warning",
  APPROVED: "bg-success-tint text-success",
  DECLINED: "bg-warning-tint text-warning",
};

export function StateBadge({ state }: { state: CaseState }) {
  return (
    <span
      className={`inline-flex items-center whitespace-nowrap rounded-full px-2.5 py-1 text-xs font-semibold ${
        TONE[state] ?? "bg-line text-muted"
      }`}
    >
      {STATE_LABEL[state]}
    </span>
  );
}

export function TierBadge({ tier }: { tier: number | null }) {
  return (
    <span className="inline-flex items-center whitespace-nowrap rounded-full border border-line px-2 py-0.5 text-xs font-semibold text-ink">
      {tier === null ? "No tier" : `Tier ${tier}`}
    </span>
  );
}

/** Past due: the warning colour always comes with an icon and words, never colour alone. */
export function OverdueFlag() {
  return (
    <span className="inline-flex items-center gap-1 whitespace-nowrap text-xs font-semibold text-warning">
      <span aria-hidden="true">⚠</span> Past due
    </span>
  );
}
