"use client";

import { useState, type FormEvent } from "react";
import Link from "next/link";
import { ChevronRight, OctagonX, Plus } from "lucide-react";
import { AutonomyBadge } from "@/components/autonomy-badge";
import { EmptyState, ErrorState, LoadingState, PageHeader } from "@/components/page";
import { Select } from "@/components/select";
import { Button } from "@/components/ui/button";
import { GlassPanel } from "@/components/ui/glass";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useBusiness, useBusinessChange, useCan } from "@/lib/api/business";
import type { Kpi, Objective } from "@/lib/api/business-schemas";
import { cn, formatCents, formatDateTime, formatPercent } from "@/lib/utils";

const STRATEGY_LABELS: Record<string, string> = {
  rules: "Ranking only (no model)",
  single: "One agent",
  supervisor: "Supervisor and specialists",
};
const RANKER_LABELS: Record<string, string> = {
  rules: "Fixed rules",
  random: "Random (for comparison)",
  average: "Best average so far",
  contextual: "Learns per customer type",
};

function formatKpi(kpi: Kpi, value: number | null): string {
  if (value === null) return "—";
  if (kpi.unit === "cents") return formatCents(value);
  return kpi.unit === "share" ? formatPercent(value, 1) : value.toLocaleString("en-US");
}

function KpiCard({ kpi }: { kpi: Kpi }) {
  const change = kpi.value !== null && kpi.previous !== null ? kpi.value - kpi.previous : 0;
  const good = kpi.better === "up" ? change > 0 : change < 0;
  return (
    <GlassPanel className="p-5">
      <p className="text-xs text-muted-foreground">{kpi.label}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums">{formatKpi(kpi, kpi.value)}</p>
      <p
        className={cn(
          "mt-1 text-xs tabular-nums",
          change === 0
            ? "text-muted-foreground"
            : good
              ? "text-emerald-700 dark:text-emerald-300"
              : "text-rose-700 dark:text-rose-300",
        )}
      >
        {change > 0 ? "Up from" : change < 0 ? "Down from" : "Before:"} {formatKpi(kpi, kpi.previous)}
      </p>
    </GlassPanel>
  );
}

function NewObjective({ onDone }: { onDone: () => void }) {
  const { data: options } = useBusiness("objectiveOptions");
  const create = useBusinessChange("createObjective", "Objective created");
  const [workflows, setWorkflows] = useState<string[]>([]);

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const hours = Number(form.get("interval"));
    create.mutate(
      {
        body: {
          name: form.get("name"),
          config: {
            workflows,
            strategy: form.get("strategy"),
            ranker: form.get("ranker"),
            holdout_rate: Number(form.get("holdout")) / 100,
            interval_hours: hours || null,
          },
        },
      },
      { onSuccess: onDone },
    );
  }

  if (!options) return <LoadingState />;
  return (
    <GlassPanel className="mb-6 p-5">
      <form onSubmit={onSubmit} className="grid gap-4 md:grid-cols-2">
        <div className="space-y-1.5 md:col-span-2">
          <Label htmlFor="objective-name">What should improve?</Label>
          <Input id="objective-name" name="name" required maxLength={200} placeholder="Bring lapsed customers back" />
        </div>
        <fieldset className="space-y-2 md:col-span-2">
          <legend className="mb-1 text-sm font-medium">Ways to work on it</legend>
          {options.workflows.map((w) => (
            <label key={w.name} className="flex items-start gap-2 text-sm">
              <input
                type="checkbox"
                className="mt-1"
                checked={workflows.includes(w.name)}
                onChange={(e) =>
                  setWorkflows((now) => (e.target.checked ? [...now, w.name] : now.filter((n) => n !== w.name)))
                }
              />
              <span>
                <span className="font-medium capitalize">{w.name}</span>
                <span className="text-muted-foreground"> · {w.description}</span>
              </span>
            </label>
          ))}
        </fieldset>
        <div className="space-y-1.5">
          <Label htmlFor="objective-strategy">Who chooses</Label>
          <Select id="objective-strategy" name="strategy" defaultValue="rules">
            {options.strategies.map((s) => (
              <option key={s} value={s}>
                {STRATEGY_LABELS[s] ?? s}
              </option>
            ))}
          </Select>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="objective-ranker">Ranking, when no model chooses</Label>
          <Select id="objective-ranker" name="ranker" defaultValue="rules">
            {options.rankers.map((r) => (
              <option key={r} value={r}>
                {RANKER_LABELS[r] ?? r}
              </option>
            ))}
          </Select>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="objective-holdout">Left alone for comparison (%)</Label>
          <Input id="objective-holdout" name="holdout" type="number" min={0} max={90} defaultValue={20} required />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="objective-interval">Run every (hours, empty for manual)</Label>
          <Input id="objective-interval" name="interval" type="number" min={1} />
        </div>
        <div className="flex gap-2 md:col-span-2">
          <Button type="submit" disabled={create.isPending || workflows.length === 0}>
            Create objective
          </Button>
          <Button type="button" variant="ghost" onClick={onDone}>
            Cancel
          </Button>
        </div>
      </form>
    </GlassPanel>
  );
}

function ObjectiveRow({ objective }: { objective: Objective }) {
  const run = objective.last_run;
  return (
    <GlassPanel as="li">
      <Link
        href={`/business/${objective.objective_id}`}
        className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-3xl p-5 focus-visible:outline-2 focus-visible:outline-ring"
      >
        <span className="min-w-0 flex-1 basis-48">
          <span className="block font-medium">{objective.name}</span>
          <span className="block text-xs text-muted-foreground">
            {objective.config.workflows.join(", ")} · {STRATEGY_LABELS[objective.config.strategy]}
            {objective.config.interval_hours ? ` · every ${objective.config.interval_hours} h` : " · started by hand"}
          </span>
        </span>
        <span className="text-xs text-muted-foreground">
          {run ? `Last run ${run.status}, ${formatDateTime(run.started_at)}` : "Never run"}
        </span>
        <span className="rounded-full border px-2 py-0.5 text-xs capitalize">{objective.status}</span>
        <ChevronRight aria-hidden className="size-4 text-muted-foreground" />
      </Link>
    </GlassPanel>
  );
}

export function BusinessView() {
  const overview = useBusiness("overview");
  const objectives = useBusiness("objectives");
  const stop = useBusinessChange("stopAutonomy", "Autonomy is off. Runs stop at their next step.");
  const canManage = useCan("manager");
  const [adding, setAdding] = useState(false);

  if (overview.isPending || objectives.isPending) return <LoadingState />;
  const error = overview.error ?? objectives.error;
  if (error || !overview.data || !objectives.data)
    return (
      <ErrorState
        error={error ?? new Error("No data")}
        onRetry={() => void Promise.all([overview.refetch(), objectives.refetch()])}
      />
    );
  const { kpis, days, autonomy, needs_attention } = overview.data;
  return (
    <>
      <PageHeader
        title="Business"
        description={`Last ${days} days compared with the ${days} before. These figures describe the shop; an objective's own page shows whether it made a difference.`}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <AutonomyBadge mode={autonomy} />
            {canManage && autonomy !== "off" && (
              <Button variant="destructive" size="sm" disabled={stop.isPending} onClick={() => stop.mutate({})}>
                <OctagonX aria-hidden /> Stop all autonomy
              </Button>
            )}
          </div>
        }
      />
      {needs_attention > 0 && (
        <p role="alert" className="mb-5 rounded-2xl border border-amber-600/30 px-4 py-3 text-sm">
          {needs_attention} change{needs_attention === 1 ? "" : "s"} couldn&apos;t be confirmed with the provider and need
          a person to check.
        </p>
      )}
      <section aria-label="Key figures" className="mb-8 grid grid-cols-2 gap-3 lg:grid-cols-3">
        {kpis.map((kpi) => (
          <KpiCard key={kpi.key} kpi={kpi} />
        ))}
      </section>
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-lg font-semibold">Objectives</h2>
        {canManage && !adding && (
          <Button size="sm" variant="outline" onClick={() => setAdding(true)}>
            <Plus aria-hidden /> New objective
          </Button>
        )}
      </div>
      {adding && <NewObjective onDone={() => setAdding(false)} />}
      {objectives.data.length === 0 ? (
        <EmptyState>No objectives yet.</EmptyState>
      ) : (
        <ul className="space-y-3" aria-label="Objectives">
          {objectives.data.map((o) => (
            <ObjectiveRow key={o.objective_id} objective={o} />
          ))}
        </ul>
      )}
    </>
  );
}
