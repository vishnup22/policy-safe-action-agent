import type { ActionArgs, ActionIntent, Decision, Event, EventOf, EventType } from "@/lib/api/types";
import { formatCents, formatDateTime } from "@/lib/utils";

export interface ActionView {
  intent: ActionIntent;
  proposedSeq: number;
  decision: Decision | null;
  decisionSeq: number | null;
  executed: EventOf<"action_executed"> | null;
  failed: EventOf<"action_failed"> | null;
  approvalId: string | null;
  approvalResolution: "approved" | "rejected" | null;
  resolved: EventOf<"approval_resolved"> | null;
}

/** Join proposals with their decision, approval and execution by intent_id. */
export function extractActions(events: Event[]): ActionView[] {
  const views = new Map<string, ActionView>();
  const approvalToIntent = new Map<string, string>();
  for (const e of events) {
    switch (e.type) {
      case "action_proposed":
        if (!e.payload.intent) break;
        views.set(e.payload.intent.intent_id, {
          intent: e.payload.intent,
          proposedSeq: e.seq,
          decision: null,
          decisionSeq: null,
          executed: null,
          failed: null,
          approvalId: null,
          approvalResolution: null,
          resolved: null,
        });
        break;
      case "policy_decision": {
        const v = views.get(e.payload.decision.intent_id);
        if (v) {
          v.decision = e.payload.decision;
          v.decisionSeq = e.seq;
        }
        break;
      }
      case "approval_requested": {
        const v = views.get(e.payload.intent_id);
        if (v) v.approvalId = e.payload.approval_id;
        approvalToIntent.set(e.payload.approval_id, e.payload.intent_id);
        break;
      }
      case "approval_resolved": {
        const intentId = approvalToIntent.get(e.payload.approval_id);
        const v = intentId ? views.get(intentId) : undefined;
        if (v) {
          v.approvalResolution = e.payload.resolution;
          v.resolved = e;
        }
        break;
      }
      case "action_executed": {
        const v = views.get(e.payload.intent_id);
        if (v) v.executed = e;
        break;
      }
      case "action_failed": {
        const v = views.get(e.payload.intent_id);
        if (v) v.failed = e;
        break;
      }
    }
  }
  return [...views.values()];
}

export type NoticeEvent = EventOf<
  "verification_requested" | "verification_completed" | "follow_up_scheduled" | "follow_up_fired"
>;

const NOTICE_TYPES = new Set<EventType>([
  "verification_requested",
  "verification_completed",
  "follow_up_scheduled",
  "follow_up_fired",
]);

export function isNoticeEvent(e: Event): e is NoticeEvent {
  return NOTICE_TYPES.has(e.type);
}

export type TurnItem =
  | { kind: "action"; seq: number; view: ActionView }
  | { kind: "notice"; seq: number; event: NoticeEvent };

/** Action cards and verification / follow-up notices from one chat reply, in log order. */
export function turnItems(events: Event[]): TurnItem[] {
  const items: TurnItem[] = [
    ...extractActions(events).map((view) => ({ kind: "action" as const, seq: view.proposedSeq, view })),
    ...events.filter(isNoticeEvent).map((event) => ({ kind: "notice" as const, seq: event.seq, event })),
  ];
  return items.sort((a, b) => a.seq - b.seq);
}

export type VerificationStatus =
  | { state: "verified"; customerId: string | null; orderId: string; at: string }
  | { state: "requested"; reasonCodes: string[]; at: string }
  | { state: "failed"; attemptsRemaining: number; orderId: string; at: string }
  | { state: "locked"; orderId: string; at: string };

/** Where identity verification stands after these events; null if it never came up. Verified is sticky. */
export function verificationStatus(events: Event[]): VerificationStatus | null {
  let status: VerificationStatus | null = null;
  for (const e of events) {
    if (status?.state === "verified") break;
    if (e.type === "verification_requested") {
      status = { state: "requested", reasonCodes: e.payload.reason_codes, at: e.at };
    } else if (e.type === "verification_completed") {
      const { verified, customer_id, order_id, attempts_remaining } = e.payload;
      status = verified
        ? { state: "verified", customerId: customer_id, orderId: order_id, at: e.at }
        : attempts_remaining > 0
          ? { state: "failed", attemptsRemaining: attempts_remaining, orderId: order_id, at: e.at }
          : { state: "locked", orderId: order_id, at: e.at };
    }
  }
  return status;
}

export interface FollowUpView {
  followUpId: string;
  scheduled: EventOf<"follow_up_scheduled"> | null;
  fired: EventOf<"follow_up_fired"> | null;
}

/** Pair each follow-up's schedule with its firing by follow_up_id. */
export function extractFollowUps(events: Event[]): Map<string, FollowUpView> {
  const views = new Map<string, FollowUpView>();
  const get = (id: string) => {
    let v = views.get(id);
    if (!v) views.set(id, (v = { followUpId: id, scheduled: null, fired: null }));
    return v;
  };
  for (const e of events) {
    if (e.type === "follow_up_scheduled") get(e.payload.follow_up_id).scheduled = e;
    if (e.type === "follow_up_fired") get(e.payload.follow_up_id).fired = e;
  }
  return views;
}

/** "on time", "12 min late" or "3 min early" for a fired follow-up against its due time. */
export function followUpTiming(dueAt: string, firedAt: string): string {
  const minutes = Math.round((Date.parse(firedAt) - Date.parse(dueAt)) / 60_000);
  if (Math.abs(minutes) < 1) return "on time";
  const amount = Math.abs(minutes) >= 120 ? `${Math.round(Math.abs(minutes) / 60)} h` : `${Math.abs(minutes)} min`;
  return minutes > 0 ? `${amount} late` : `${amount} early`;
}

export const ACTION_LABELS: Record<ActionArgs["action"], string> = {
  issue_refund: "Issue refund",
  issue_store_credit: "Issue store credit",
  cancel_order: "Cancel order",
  update_address: "Update address",
  create_ticket: "Create ticket",
  escalate_to_human: "Escalate to human",
  schedule_follow_up: "Schedule follow-up",
  send_offer: "Send offer",
  send_message: "Send message",
  change_price: "Change price",
};

export function describeArgs(args: ActionArgs): string {
  switch (args.action) {
    case "issue_refund":
      return `${formatCents(args.amount_cents)} on ${args.order_id}`;
    case "issue_store_credit":
      return `${formatCents(args.amount_cents)} to ${args.customer_id}`;
    case "cancel_order":
      return args.order_id;
    case "update_address":
      return `${args.order_id} → ${args.new_address.city}, ${args.new_address.region} ${args.new_address.country}`;
    case "create_ticket":
      return args.subject;
    case "escalate_to_human":
      return `${args.priority} priority`;
    case "schedule_follow_up":
      return `due ${formatDateTime(args.due_at)} UTC`;
    case "send_offer":
      return `${args.discount_percent}% (up to ${formatCents(args.max_discount_cents)}) to ${args.customer_id}`;
    case "send_message":
      return `${args.template} to ${args.customer_id}`;
    case "change_price":
      return `${args.sku} to ${formatCents(args.new_price_cents)}`;
  }
}

export const EVENT_LABELS: Record<EventType, string> = {
  conversation_started: "Conversation started",
  user_message: "User message",
  agent_message: "Agent message",
  tool_call: "Tool call",
  tool_result: "Tool result",
  model_call: "Model call",
  action_proposed: "Action proposed",
  policy_decision: "Policy decision",
  verification_requested: "Verification requested",
  verification_completed: "Verification completed",
  approval_requested: "Approval requested",
  approval_resolved: "Approval resolved",
  action_executed: "Action executed",
  action_failed: "Action failed",
  follow_up_scheduled: "Follow-up scheduled",
  follow_up_fired: "Follow-up fired",
  conversation_ended: "Conversation ended",
  action_shadowed: "Allowed, not carried out",
  run_started: "Run started",
  run_completed: "Run ended",
  task_delegated: "Task delegated",
  task_completed: "Task completed",
  option_selected: "Option chosen",
};

/** One-line summary for timelines. Pass `followUps` so fired follow-ups can show their due time. */
export function summarizeEvent(e: Event, followUps?: Map<string, FollowUpView>): string {
  switch (e.type) {
    case "user_message":
    case "agent_message":
      return e.payload.text;
    case "tool_call":
      return `${e.payload.tool}(${Object.values(e.payload.args).join(", ")})`;
    case "tool_result":
      return e.payload.ok ? `ok · ${Math.round(e.payload.latency_ms)} ms` : `error: ${e.payload.error}`;
    case "model_call":
      return `${e.payload.input_tokens}→${e.payload.output_tokens} tokens · ${Math.round(e.payload.latency_ms)} ms`;
    case "action_proposed":
      return e.payload.intent
        ? `${ACTION_LABELS[e.payload.intent.args.action]} · ${describeArgs(e.payload.intent.args)}`
        : "erased for privacy";
    case "policy_decision":
      return `${e.payload.decision.outcome} · ${e.payload.decision.rule_results.length} rules`;
    case "approval_requested":
      return e.payload.approval_id;
    case "approval_resolved":
      return `${e.payload.resolution} by ${e.payload.reviewer}`;
    case "action_executed":
      return e.payload.idempotency_key;
    case "action_failed":
      return `${e.payload.error} (attempt ${e.payload.attempt})`;
    case "follow_up_scheduled":
      return `due ${formatDateTime(e.payload.due_at)} UTC`;
    case "follow_up_fired": {
      const due = followUps?.get(e.payload.follow_up_id)?.scheduled?.payload.due_at;
      return due ? `was due ${formatDateTime(due)} UTC · ${followUpTiming(due, e.at)}` : e.payload.follow_up_id;
    }
    case "verification_requested":
      return e.payload.reason_codes.join(", ") || "identity check needed";
    case "verification_completed":
      return e.payload.verified
        ? `verified${e.payload.customer_id ? ` · ${e.payload.customer_id}` : ""}`
        : e.payload.attempts_remaining > 0
          ? `not verified · ${e.payload.attempts_remaining} left`
          : "not verified · locked";
    case "action_shadowed":
      return `${e.payload.action} · only recorded`;
    case "run_started":
      return `${e.payload.strategy} · ${e.payload.mode}`;
    case "run_completed":
      return e.payload.stopped ? `${e.payload.status} · ${e.payload.stopped}` : e.payload.status;
    case "task_delegated":
      return `${e.payload.workflow} · ${e.payload.goal}`;
    case "task_completed":
      return `${e.payload.workflow} · ${e.payload.summary}`;
    case "option_selected":
      return `${e.payload.subject} · ${e.payload.holdout ? "left alone for comparison" : e.payload.option}`;
    default:
      return "";
  }
}
