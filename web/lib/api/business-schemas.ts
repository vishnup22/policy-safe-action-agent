/** Zod mirrors of the models in src/psa/api/business.py. */
import { z } from "zod";

const time = z.iso.datetime({ offset: true });
const count = z.number().int().nonnegative();

export const RoleSchema = z.enum(["viewer", "reviewer", "manager", "admin"]);
export const AutonomySchema = z.enum(["off", "shadow", "live"]);
export const RunStatusSchema = z.enum(["running", "completed", "stopped", "failed"]);
export const ObjectiveStatusSchema = z.enum(["active", "paused", "archived"]);
export const ConnectionModeSchema = z.enum(["read_only", "shadow", "live"]);

export const MeSchema = z.object({
  username: z.string(),
  role: RoleSchema,
  tenant_id: z.string(),
  tenant_name: z.string(),
});

export const KpiSchema = z.object({
  key: z.string(),
  label: z.string(),
  unit: z.enum(["cents", "share", "count"]),
  better: z.enum(["up", "down"]),
  value: z.number().nullable(),
  previous: z.number().nullable(),
});

export const OverviewSchema = z.object({
  kpis: z.array(KpiSchema),
  days: count,
  autonomy: AutonomySchema,
  active_objectives: count,
  running: count,
  needs_attention: count,
});

export const RunSchema = z.object({
  run_id: z.string(),
  objective_id: z.string(),
  conversation_id: z.string(),
  strategy: z.string(),
  mode: AutonomySchema,
  status: RunStatusSchema,
  requested_by: z.string(),
  started_at: time,
  finished_at: time.nullable(),
  usage: z.object({ actions: count, cost_cents: count, model_calls: count, tokens: count }).partial(),
  result: z
    .object({
      considered: count,
      results: z.record(z.string(), count),
      stopped: z.string().nullable(),
      notes: z.array(z.string()),
    })
    .partial(),
});

export const ObjectiveConfigSchema = z.object({
  domain: z.string(),
  policy_set: z.string(),
  workflows: z.array(z.string()),
  holdout_rate: z.number().min(0).max(1),
  ranker: z.string(),
  strategy: z.string(),
  subjects_per_run: count,
  interval_hours: count.nullable(),
  budget: z.object({
    max_actions: count,
    max_cost_cents: count,
    max_model_calls: count,
    max_tokens: count,
    max_minutes: count,
  }),
});

export const ObjectiveSchema = z.object({
  objective_id: z.string(),
  name: z.string(),
  metric: z.string(),
  target: z.number().nullable(),
  status: ObjectiveStatusSchema,
  config: ObjectiveConfigSchema,
  created_at: time,
  last_run: RunSchema.nullable(),
});

const GroupSchema = z.object({
  subjects: count,
  conversion_rate: z.number(),
  margin_per_subject_cents: z.number(),
});

export const ResultSchema = z.object({
  treated: GroupSchema,
  holdout: GroupSchema,
  lift_cents: z.number().nullable(),
  lift_low_cents: z.number().nullable(),
  lift_high_cents: z.number().nullable(),
  verdict: z.enum(["not_enough_data", "no_clear_effect", "better", "worse"]),
  simulated: z.boolean(),
});

export const ObjectiveDetailSchema = ObjectiveSchema.extend({ result: ResultSchema, runs: z.array(RunSchema) });

export const ObjectiveOptionsSchema = z.object({
  workflows: z.array(z.object({ name: z.string(), description: z.string(), metric: z.string() })),
  rankers: z.array(z.string()),
  strategies: z.array(z.string()),
});

export const LimitSchema = z.object({
  action: z.string(),
  window_hours: z.number().int().positive(),
  max_cents: count.nullable(),
  max_count: count.nullable(),
});

export const ControlsSchema = z.object({
  autonomy: AutonomySchema,
  paused_actions: z.array(z.string()),
  policies: z.record(z.string(), z.string()),
  limits: z.array(LimitSchema),
  actions: z.array(z.string()),
});

export const ConnectionSchema = z.object({
  connection_id: z.string(),
  provider: z.string(),
  account: z.string(),
  mode: ConnectionModeSchema,
  synced_at: time.nullable(),
  waiting: count,
  failed: count,
});

export const OperatorSchema = z.object({
  operator_id: z.string(),
  username: z.string(),
  role: RoleSchema,
  status: z.enum(["active", "disabled"]),
  created_at: time,
});

export const AccessItemSchema = z.object({
  operator_id: z.string(),
  action: z.string(),
  resource: z.string(),
  at: time,
});

export const OptOutSchema = z.object({ customer_id: z.string() });

export const ErasureSchema = z.object({
  customer_id: z.string(),
  conversations: count,
  readable_messages: count,
});

export type Role = z.infer<typeof RoleSchema>;
export type Autonomy = z.infer<typeof AutonomySchema>;
export type Kpi = z.infer<typeof KpiSchema>;
export type Run = z.infer<typeof RunSchema>;
export type Objective = z.infer<typeof ObjectiveSchema>;
export type ObjectiveDetail = z.infer<typeof ObjectiveDetailSchema>;
export type ObjectiveResult = z.infer<typeof ResultSchema>;
export type Controls = z.infer<typeof ControlsSchema>;
export type Limit = z.infer<typeof LimitSchema>;
export type Connection = z.infer<typeof ConnectionSchema>;
export type Operator = z.infer<typeof OperatorSchema>;
