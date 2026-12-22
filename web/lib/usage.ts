import type { ConversationSummary, CostBasis, Event, Usage } from "@/lib/api/types";

export const EMPTY_USAGE: Usage = {
  model_calls: 0,
  input_tokens: 0,
  output_tokens: 0,
  model_latency_ms: 0,
  cost_usd: 0,
  cost_basis: "none",
};

const round = (value: number, digits: number) => Number(value.toFixed(digits));

/** Mirrors psa.llm.pricing.total_cost: any unpriced part makes the total unpriced. */
export function combineBasis(a: CostBasis, b: CostBasis): CostBasis {
  if (a === "none") return b;
  if (b === "none") return a;
  if (a === "unpriced" || b === "unpriced") return "unpriced";
  return a === b ? a : "mixed";
}

function add(a: Usage, b: Usage): Usage {
  const basis = combineBasis(a.cost_basis, b.cost_basis);
  return {
    model_calls: a.model_calls + b.model_calls,
    input_tokens: a.input_tokens + b.input_tokens,
    output_tokens: a.output_tokens + b.output_tokens,
    model_latency_ms: round(a.model_latency_ms + b.model_latency_ms, 2),
    cost_usd:
      basis === "unpriced" || a.cost_usd === null || b.cost_usd === null
        ? null
        : round(a.cost_usd + b.cost_usd, 6),
    cost_basis: basis,
  };
}

/** Events written before cost bases existed have no basis; a cost of 0 there meant unpriced. */
function callBasis(cost: number | null, basis: CostBasis | undefined): CostBasis {
  if (basis) return basis;
  return cost ? "token_price" : "unpriced";
}

export function usageFromEvents(events: Event[]): Usage {
  return events.reduce<Usage>((total, e) => {
    if (e.type !== "model_call") return total;
    const basis = callBasis(e.payload.cost_usd, e.payload.cost_basis);
    return add(total, {
      model_calls: 1,
      input_tokens: e.payload.input_tokens,
      output_tokens: e.payload.output_tokens,
      model_latency_ms: e.payload.latency_ms,
      cost_usd: basis === "unpriced" ? null : e.payload.cost_usd,
      cost_basis: basis,
    });
  }, EMPTY_USAGE);
}

export function totalUsage(conversations: ConversationSummary[]): Usage {
  return conversations.reduce<Usage>((total, c) => add(total, c.usage), EMPTY_USAGE);
}
