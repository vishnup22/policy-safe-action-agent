"use client";

import Link from "next/link";
import { ArrowLeft, Pause, Play, RotateCw, Square } from "lucide-react";
import { AutonomyBadge } from "@/components/autonomy-badge";
import { EmptyState, ErrorState, LoadingState, PageHeader } from "@/components/page";
import { Button } from "@/components/ui/button";
import { GlassPanel } from "@/components/ui/glass";
import { useBusiness, useBusinessChange, useCan } from "@/lib/api/business";
import type { ObjectiveResult, Run } from "@/lib/api/business-schemas";
import { formatCents, formatDateTime, formatPercent } from "@/lib/utils";

const VERDICT: Record<ObjectiveResult["verdict"], string> = {
  not_enough_data: "Not enough data yet. At least 100 customers are needed in each group.",
  no_clear_effect: "No clear effect: the difference could be chance.",
  better: "Better than doing nothing.",
  worse: "Worse than doing nothing. Consider pausing it.",
};
const OUTCOMES: Record<string, string> = {
  executed: "done",
  shadowed: "would have been done",
  awaiting_approval: "waiting for approval",
  nothing: "left alone",
  pending: "being confirmed",
  refused: "refused by policy",
  failed: "failed",
  taken: "already handled",
};

function Result({ result }: { result: ObjectiveResult }) {
  const groups = [
    { label: "Treated", ...result.treated },
    { label: "Left alone", ...result.holdout },
  ];
  return (
    <GlassPanel as="section" aria-label="Effect" className="mb-6 p-5">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="font-semibold">{VERDICT[result.verdict]}</h2>
        {result.simulated && (
          <span className="rounded-full border border-violet-500/40 px-2 text-xs text-violet-700 dark:text-violet-200">
            Simulated, not a business result
          </span>
        )}
      </div>
      {result.lift_cents !== null && result.lift_low_cents !== null && result.lift_high_cents !== null && (
        <p className="mt-1 text-sm text-muted-foreground tabular-nums">
          {formatCents(result.lift_cents)} margin per customer (95% interval {formatCents(result.lift_low_cents)} to{" "}
          {formatCents(result.lift_high_cents)})
        </p>
      )}
      <table className="mt-4 w-full text-left text-sm tabular-nums">
        <thead className="text-xs text-muted-foreground">
          <tr>
            <th className="font-normal">Group</th>
            <th className="font-normal">Customers</th>
            <th className="font-normal">Bought</th>
            <th className="font-normal">Margin each</th>
          </tr>
        </thead>
        <tbody>
          {groups.map((g) => (
            <tr key={g.label}>
              <th scope="row" className="py-1 font-medium">
                {g.label}
              </th>
              <td>{g.subjects}</td>
              <td>{formatPercent(g.conversion_rate, 1)}</td>
              <td>{formatCents(g.margin_per_subject_cents)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </GlassPanel>
  );
}

function RunRow({ run, canManage }: { run: Run; canManage: boolean }) {
  const stop = useBusinessChange("stopRun", "The run stops at its next step");
  const results = Object.entries(run.result.results ?? {});
  return (
    <GlassPanel as="li" className="flex flex-wrap items-center gap-x-4 gap-y-2 p-5 text-sm">
      <div className="min-w-0 flex-1 basis-60">
        <p className="font-medium">
          <span className="capitalize">{run.status}</span> · {formatDateTime(run.started_at)} UTC
        </p>
        <p className="text-xs text-muted-foreground">
          {results.length > 0
            ? results.map(([name, n]) => `${n} ${OUTCOMES[name] ?? name}`).join(", ")
            : run.status === "running"
              ? "Working…"
              : "Nothing to do"}
          {run.usage.cost_cents ? ` · up to ${formatCents(run.usage.cost_cents)} promised` : ""}
          {run.usage.model_calls ? ` · ${run.usage.model_calls} model calls` : ""}
        </p>
        {run.result.stopped && <p className="text-xs text-muted-foreground">Ended early: {run.result.stopped}</p>}
      </div>
      <AutonomyBadge mode={run.mode} />
      <Link href={`/conversations/${run.conversation_id}`} className="text-xs underline underline-offset-2">
        Every step
      </Link>
      {canManage && run.status === "running" && (
        <Button size="sm" variant="destructive" onClick={() => stop.mutate({ id: run.run_id })}>
          <Square aria-hidden /> Stop
        </Button>
      )}
    </GlassPanel>
  );
}

export function ObjectiveView({ id }: { id: string }) {
  const { data, error, isPending, refetch } = useBusiness("objective", { id, refetchInterval: 5000 });
  const start = useBusinessChange("startRun", "Run started");
  const setStatus = useBusinessChange("setObjectiveStatus");
  const canManage = useCan("manager");

  if (isPending) return <LoadingState />;
  if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
  const running = data.runs.some((r) => r.status === "running");
  const active = data.status === "active";
  return (
    <>
      <Link href="/business" className="mb-3 inline-flex items-center gap-1 text-sm text-muted-foreground">
        <ArrowLeft aria-hidden className="size-4" /> Business
      </Link>
      <PageHeader
        title={data.name}
        description={`${data.config.workflows.join(", ")} · ${formatPercent(data.config.holdout_rate)} left alone for comparison · at most ${data.config.budget.max_actions} actions and ${formatCents(data.config.budget.max_cost_cents)} per run`}
        actions={
          canManage && (
            <div className="flex gap-2">
              <Button
                variant="outline"
                disabled={setStatus.isPending}
                onClick={() => setStatus.mutate({ id, body: { status: active ? "paused" : "active" } })}
              >
                {active ? <Pause aria-hidden /> : <Play aria-hidden />} {active ? "Pause" : "Resume"}
              </Button>
              <Button
                disabled={!active || running || start.isPending}
                onClick={() => start.mutate({ id, body: {} })}
              >
                <RotateCw aria-hidden /> Run now
              </Button>
            </div>
          )
        }
      />
      <Result result={data.result} />
      <h2 className="mb-3 text-lg font-semibold">Runs</h2>
      {data.runs.length === 0 ? (
        <EmptyState>No runs yet.</EmptyState>
      ) : (
        <ul className="space-y-3" aria-label="Runs">
          {data.runs.map((run) => (
            <RunRow key={run.run_id} run={run} canManage={canManage} />
          ))}
        </ul>
      )}
    </>
  );
}
