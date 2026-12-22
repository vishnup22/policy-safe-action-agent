import { describe, expect, it } from "vitest";
import type { ConversationSummary, Event } from "@/lib/api/types";
import { combineBasis, EMPTY_USAGE, totalUsage, usageFromEvents } from "@/lib/usage";

function modelCall(seq: number, payload: Record<string, unknown>): Event {
  return {
    seq,
    conversation_id: "conv_1",
    type: "model_call",
    at: "2026-11-21T12:00:00Z",
    policy_version: null,
    payload: { model: "m", input_tokens: 10, output_tokens: 5, latency_ms: 100, ...payload },
  } as Event;
}

function summary(usage: ConversationSummary["usage"]): ConversationSummary {
  return {
    conversation_id: "conv_1",
    started_at: "2026-11-21T12:00:00Z",
    last_event_at: "2026-11-21T12:00:00Z",
    customer_id: null,
    status: "active",
    message_count: 1,
    actions_executed: 0,
    actions_blocked: 0,
    usage,
  };
}

describe("model usage cost bases", () => {
  it("combines bases like the API", () => {
    expect(combineBasis("none", "calibrated_gpu")).toBe("calibrated_gpu");
    expect(combineBasis("token_price", "token_price")).toBe("token_price");
    expect(combineBasis("token_price", "calibrated_gpu")).toBe("mixed");
    expect(combineBasis("calibrated_gpu", "unpriced")).toBe("unpriced");
  });

  it("sums priced calls and never reports an unpriced call as free", () => {
    const priced = usageFromEvents([
      modelCall(1, { cost_usd: 0.001, cost_basis: "token_price" }),
      modelCall(2, { cost_usd: 0.002, cost_basis: "token_price" }),
    ]);
    expect(priced.cost_usd).toBe(0.003);
    expect(priced.cost_basis).toBe("token_price");

    const unpriced = usageFromEvents([
      modelCall(1, { cost_usd: 0.001, cost_basis: "token_price" }),
      modelCall(2, { cost_usd: null, cost_basis: "unpriced" }),
    ]);
    expect(unpriced.cost_usd).toBeNull();
    expect(unpriced.cost_basis).toBe("unpriced");
  });

  it("reads legacy events without a basis: zero cost meant unpriced", () => {
    expect(usageFromEvents([modelCall(1, { cost_usd: 0 })]).cost_basis).toBe("unpriced");
    expect(usageFromEvents([modelCall(1, { cost_usd: 0.5 })]).cost_basis).toBe("token_price");
    expect(usageFromEvents([])).toEqual(EMPTY_USAGE);
  });

  it("totals conversations", () => {
    const total = totalUsage([
      summary({ ...EMPTY_USAGE, model_calls: 1, cost_usd: 0.01, cost_basis: "calibrated_gpu" }),
      summary({ ...EMPTY_USAGE, model_calls: 2, cost_usd: null, cost_basis: "unpriced" }),
    ]);
    expect(total.model_calls).toBe(3);
    expect(total.cost_usd).toBeNull();
  });
});
