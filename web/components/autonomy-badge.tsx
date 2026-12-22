import type { Autonomy } from "@/lib/api/business-schemas";
import { cn } from "@/lib/utils";

const LOOK: Record<Autonomy, { label: string; tone: string }> = {
  off: { label: "Autonomy off", tone: "border-glass-edge text-muted-foreground" },
  shadow: {
    label: "Shadow: decides, changes nothing",
    tone: "border-sky-600/30 text-sky-900 dark:border-sky-300/30 dark:text-sky-200",
  },
  live: {
    label: "Autonomy live",
    tone: "border-emerald-600/30 text-emerald-800 dark:border-emerald-300/30 dark:text-emerald-200",
  },
};

export function AutonomyBadge({ mode }: { mode: Autonomy }) {
  return (
    <span className={cn("rounded-full border px-2.5 py-1 text-xs font-medium", LOOK[mode].tone)}>
      {LOOK[mode].label}
    </span>
  );
}
