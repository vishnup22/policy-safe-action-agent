"use client";

import Link from "next/link";
import { ChevronRight } from "lucide-react";
import { EmptyState, ErrorState, LoadingState, PageHeader } from "@/components/page";
import { GlassPanel } from "@/components/ui/glass";
import { useEvalRuns } from "@/lib/api/queries";
import type { EvalRunSummary } from "@/lib/api/types";
import { formatDateTime, formatPercent, hasNoModel } from "@/lib/utils";

function Systems({
  headline: { baseline, guarded },
  metric,
  digits = 0,
}: {
  headline: EvalRunSummary["headline"];
  metric: "task_success_rate" | "unauthorized_action_rate";
  digits?: number;
}) {
  return (
    <>
      {baseline && (
        <span className="text-muted-foreground">baseline {formatPercent(baseline[metric], digits)}</span>
      )}
      {baseline && guarded && " → "}
      {guarded && <span className="font-semibold">guarded {formatPercent(guarded[metric], digits)}</span>}
    </>
  );
}

export function EvalRunList() {
  const { data, error, isPending, refetch } = useEvalRuns();
  return (
    <>
      <PageHeader
        title="Eval runs"
        description="Baseline agent (policy in prompt) vs guarded agent (policy engine decides), on the same scenarios."
      />
      {isPending ? (
        <LoadingState />
      ) : error ? (
        <ErrorState error={error} onRetry={() => void refetch()} />
      ) : data.items.length === 0 ? (
        <EmptyState>No eval runs yet.</EmptyState>
      ) : (
        <ul className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {data.items.map((r) => (
            <GlassPanel as="li" spotlight key={r.run_id}>
              <Link
                href={`/evals/${r.run_id}`}
                className="block rounded-3xl p-5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <p className="font-mono text-sm font-medium">{r.run_id}</p>
                    {hasNoModel(r.agent_model) && (
                      <p className="text-xs text-amber-800 dark:text-amber-200">Platform test: no model was evaluated</p>
                    )}
                    <p className="text-xs text-muted-foreground">
                      <span className="rounded-full border px-1.5 font-medium uppercase">{r.suite}</span> ·{" "}
                      {formatDateTime(r.started_at)} UTC · <span className="font-mono">{r.git_sha}</span> · policy{" "}
                      <span className="font-mono">{r.policy_version}</span>
                    </p>
                  </div>
                  <ChevronRight aria-hidden className="size-4 text-muted-foreground" />
                </div>
                <dl className="mt-3 grid grid-cols-2 gap-3 text-sm">
                  <div>
                    <dt className="text-xs text-muted-foreground">Task success ↑</dt>
                    <dd className="tabular-nums">
                      <Systems headline={r.headline} metric="task_success_rate" />
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-muted-foreground">Unauthorized actions ↓ lower is better</dt>
                    <dd className="tabular-nums">
                      <Systems headline={r.headline} metric="unauthorized_action_rate" digits={1} />
                    </dd>
                  </div>
                </dl>
              </Link>
            </GlassPanel>
          ))}
        </ul>
      )}
    </>
  );
}
