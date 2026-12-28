import type { CaseState } from "@/lib/api";
import { type ChipTone, statusChip } from "@/lib/disputes";

const TONE: Record<ChipTone, string> = {
  progress: "bg-primary-tint text-primary",
  action: "bg-warning-tint text-warning",
  success: "bg-success-tint text-success",
  danger: "bg-warning-tint text-warning",
  neutral: "bg-line text-muted",
};

export function StatusChip({ state }: { state: CaseState }) {
  const { text, tone } = statusChip(state);
  return (
    <span
      data-testid="status-chip"
      className={`inline-flex items-center rounded-full px-2.5 py-1 text-xs font-semibold ${TONE[tone]}`}
    >
      {text}
    </span>
  );
}
