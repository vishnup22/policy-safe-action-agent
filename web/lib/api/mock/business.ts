import { ApiError } from "../client";
import type { Connection, Controls, Objective, ObjectiveResult, Operator, Run } from "../business-schemas";
import { ROUTES, type CallOptions, type RouteName, type RouteResult } from "../routes";

const NOW = Date.parse("2026-11-21T12:00:00Z");
const ago = (hours: number) => new Date(NOW - hours * 3_600_000).toISOString();

const RESULT: ObjectiveResult = {
  treated: { subjects: 412, conversion_rate: 0.17, margin_per_subject_cents: 612.4 },
  holdout: { subjects: 108, conversion_rate: 0.12, margin_per_subject_cents: 498.1 },
  lift_cents: 114.3,
  lift_low_cents: -21.6,
  lift_high_cents: 250.2,
  verdict: "no_clear_effect",
  simulated: true,
};
const EMPTY: ObjectiveResult = {
  treated: { subjects: 0, conversion_rate: 0, margin_per_subject_cents: 0 },
  holdout: { subjects: 0, conversion_rate: 0, margin_per_subject_cents: 0 },
  lift_cents: null,
  lift_low_cents: null,
  lift_high_cents: null,
  verdict: "not_enough_data",
  simulated: true,
};
const CONFIG: Objective["config"] = {
  domain: "growth",
  policy_set: "larkspur-growth",
  workflows: ["retention"],
  holdout_rate: 0.2,
  ranker: "contextual",
  strategy: "rules",
  subjects_per_run: 50,
  interval_hours: 24,
  budget: { max_actions: 50, max_cost_cents: 25000, max_model_calls: 60, max_tokens: 300000, max_minutes: 30 },
};

/** A small in-memory shop. Sample figures only; nothing here was measured. */
export class MockBusiness {
  private n = 0;
  private controls: Controls = {
    autonomy: "shadow",
    paused_actions: [],
    policies: { "larkspur-returns": "2026.12.21-1" },
    limits: [{ action: "issue_refund", window_hours: 24, max_cents: 200000, max_count: null }],
    actions: [
      "cancel_order", "change_price", "create_ticket", "escalate_to_human", "issue_refund",
      "issue_store_credit", "schedule_follow_up", "send_message", "send_offer", "update_address",
    ],
  };
  private runs: Run[] = [
    {
      run_id: "run_demo1", objective_id: "obj_demo1", conversation_id: "conv_8f3k2l1m", strategy: "rules",
      mode: "shadow", status: "completed", requested_by: "schedule", started_at: ago(5), finished_at: ago(4.9),
      usage: { actions: 31, cost_cents: 21400, model_calls: 0, tokens: 0 },
      result: { considered: 38, results: { shadowed: 31, nothing: 7 }, stopped: null, notes: [] },
    },
  ];
  private objectives: Objective[] = [
    {
      objective_id: "obj_demo1", name: "Bring lapsed customers back", metric: "repeat_purchase_rate",
      target: 0.35, status: "active", config: CONFIG, created_at: ago(400), last_run: null,
    },
  ];
  private connections: Connection[] = [
    {
      connection_id: "con_demo1", provider: "shopify", account: "larkspur-dev.myshopify.com", mode: "read_only",
      synced_at: ago(0.5), waiting: 0, failed: 0,
    },
  ];
  private operators: Operator[] = [
    { operator_id: "opr_demo", username: "demo", role: "admin", status: "active", created_at: ago(900) },
    { operator_id: "opr_riley", username: "riley", role: "reviewer", status: "active", created_at: ago(700) },
  ];
  private log = [{ operator_id: "opr_demo", action: "controls.limits", resource: "issue_refund", at: ago(20) }];

  call<N extends RouteName>(name: N, { id = "", body }: CallOptions = {}): RouteResult<N> {
    // Parsing keeps the mock honest: it can't return a shape the real API never would.
    return ROUTES[name].schema.parse(this.answer(name, id, body as never)) as RouteResult<N>;
  }

  // eslint-disable-next-line @typescript-eslint/no-explicit-any -- request bodies differ per route
  private answer(name: RouteName, id: string, body: any): unknown {
    switch (name) {
      case "me":
        return { username: "demo", role: "admin", tenant_id: "default", tenant_name: "Larkspur Goods" };
      case "overview":
        return {
          days: 30,
          autonomy: this.controls.autonomy,
          active_objectives: this.objectives.filter((o) => o.status === "active").length,
          running: 0,
          needs_attention: 0,
          kpis: [
            { key: "net_revenue", label: "Net revenue", unit: "cents", better: "up", value: 4821300, previous: 4510200 },
            { key: "orders", label: "Orders", unit: "count", better: "up", value: 412, previous: 398 },
            { key: "gross_margin", label: "Gross margin", unit: "share", better: "up", value: 0.43, previous: 0.44 },
            { key: "repeat_purchase_rate", label: "Orders from returning customers", unit: "share", better: "up", value: 0.31, previous: 0.29 },
            { key: "refund_rate", label: "Revenue refunded", unit: "share", better: "down", value: 0.06, previous: 0.08 },
            { key: "late_delivery_rate", label: "Deliveries over 7 days", unit: "share", better: "down", value: null, previous: null },
          ],
        };
      case "objectiveOptions":
        return {
          workflows: [
            { name: "retention", description: "Bring back customers who haven't ordered for 45 to 180 days", metric: "repeat_purchase_rate" },
            { name: "revenue", description: "Suggest another purchase to recent customers", metric: "margin_per_subject" },
            { name: "profitability", description: "Raise prices of products that earn too little", metric: "gross_margin" },
            { name: "operations", description: "Tell customers about late deliveries before they have to ask", metric: "late_delivery_rate" },
          ],
          rankers: ["rules", "random", "average", "contextual"],
          strategies: ["rules", "single", "supervisor"],
        };
      case "objectives":
        return this.objectives.map((o) => this.withRun(o));
      case "objective": {
        const objective = this.withRun(this.find(id));
        return {
          ...objective,
          result: id === "obj_demo1" ? RESULT : EMPTY,
          runs: this.runs.filter((r) => r.objective_id === id),
        };
      }
      case "createObjective": {
        const made: Objective = {
          objective_id: this.next("obj"), name: body.name, metric: "repeat_purchase_rate", target: null,
          status: "active", config: { ...CONFIG, ...body.config }, created_at: ago(0), last_run: null,
        };
        this.objectives = [made, ...this.objectives];
        return made;
      }
      case "setObjectiveStatus":
        this.find(id).status = body.status;
        return this.withRun(this.find(id));
      case "startRun": {
        const { config, status } = this.find(id);
        if (status !== "active") throw new ApiError(409, "CONFLICT", `the objective is ${status}`);
        if (this.controls.autonomy === "off")
          throw new ApiError(409, "CONFLICT", "autonomous actions are switched off");
        const outcome = this.controls.autonomy === "live" ? "executed" : "shadowed";
        const run: Run = {
          run_id: this.next("run"), objective_id: id, conversation_id: "conv_8f3k2l1m", strategy: config.strategy,
          mode: this.controls.autonomy, status: "completed", requested_by: "opr_demo", started_at: ago(0),
          finished_at: ago(0), usage: { actions: 12, cost_cents: 8200, model_calls: 0, tokens: 0 },
          result: { considered: 14, results: { [outcome]: 12, nothing: 2 }, stopped: null, notes: [] },
        };
        this.runs = [run, ...this.runs];
        return run;
      }
      case "stopRun":
        return this.runs.find((r) => r.run_id === id);
      case "controls":
        return this.controls;
      case "saveControls":
        this.controls = { ...this.controls, ...body };
        return this.controls;
      case "stopAutonomy":
        this.controls = { ...this.controls, autonomy: "off" };
        return this.controls;
      case "connections":
        return this.connections;
      case "addConnection":
        throw new ApiError(422, "VALIDATION_ERROR", `no credentials are configured for ${body.account}`);
      case "setConnectionMode":
        this.connections = this.connections.map((c) => (c.connection_id === id ? { ...c, mode: body.mode } : c));
        return this.connections.find((c) => c.connection_id === id);
      case "operators":
        return this.operators;
      case "addOperator": {
        const made: Operator = {
          operator_id: this.next("opr"), username: body.username, role: body.role, status: "active", created_at: ago(0),
        };
        this.operators = [...this.operators, made];
        return made;
      }
      case "changeOperator":
        this.operators = this.operators.map((o) => (o.operator_id === id ? { ...o, ...body } : o));
        return this.operators.find((o) => o.operator_id === id);
      case "accessLog":
        return this.log;
      case "optOut":
        return { customer_id: id };
      case "eraseCustomer":
        return { customer_id: id, conversations: 1, readable_messages: 0 };
    }
  }

  private next(prefix: string) {
    return `${prefix}_mock${++this.n}`;
  }

  private find(id: string): Objective {
    const found = this.objectives.find((o) => o.objective_id === id);
    if (!found) throw new ApiError(404, "NOT_FOUND", "Objective not found");
    return found;
  }

  private withRun(objective: Objective): Objective {
    return { ...objective, last_run: this.runs.find((r) => r.objective_id === objective.objective_id) ?? null };
  }
}
