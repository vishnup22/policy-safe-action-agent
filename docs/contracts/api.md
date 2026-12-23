# API Contract v0.3

The HTTP contract between the FastAPI backend (`src/psa/api/`) and the web console (`web/`).
JSON field names and enums mirror the Pydantic models in `src/psa/domain/` exactly — **those models are the source of truth**; this file documents them for the frontend.

- Base URL: `NEXT_PUBLIC_API_URL` (default `http://localhost:8000`)
- All endpoints are under `/api`; all except sign-in and health require `Authorization: Bearer <token>`
- Timestamps: ISO-8601 UTC strings. Money: integer cents (`*_cents`).
- Errors: `{ "error": { "code": string, "message": string } }` with 4xx/5xx status

Changing this contract requires a PR that updates the Pydantic models, this file and the web client together.

---

## Auth
### `POST /api/auth/demo-login`
```json
// request
{ "passcode": "string" }
// 200
{ "token": "string", "expires_at": "2026-11-22T12:00:00Z" }
```

Demo sign-in is refused when `PSA_PROFILE` is `pilot` or `production`. Named operators use `POST /api/auth/login` with `username` and `password`, and get the same response. An OIDC access token works as a bearer token directly when `OIDC_ISSUER` is set. Too many attempts return `429`.

`GET /api/auth/me` returns `username`, `role`, `tenant_id` and `tenant_name`. `POST /api/auth/logout` signs the operator out everywhere (`204`).

Roles, each including the ones before: `viewer` reads, `reviewer` also chats and resolves approvals, `manager` also runs objectives and can switch autonomy off, `admin` also changes settings, connections and people. A role that is too low gets `403`. Every request sees only the operator's own tenant.

## Conversations
### `POST /api/conversations`
Start a conversation. `customer_email` is optional (simulates a logged-in customer).
```json
// request
{ "customer_email": "maya.r@example.com" }
// 201
{ "conversation_id": "conv_8f3k2l1m", "started_at": "2026-11-21T12:00:00Z" }
```

### `GET /api/conversations?limit=50&cursor=<opaque>`
```json
{
  "items": [
    {
      "conversation_id": "conv_8f3k2l1m",
      "started_at": "2026-11-21T12:00:00Z",
      "last_event_at": "2026-11-21T12:03:10Z",
      "customer_id": "cus_k2m9x1",
      "status": "active | ended | awaiting_approval",
      "message_count": 8,
      "actions_executed": 1,
      "actions_blocked": 2,
      "usage": {
        "model_calls": 6,
        "input_tokens": 14200,
        "output_tokens": 610,
        "model_latency_ms": 8400.5,
        "cost_usd": null,
        "cost_basis": "unpriced"
      }
    }
  ],
  "next_cursor": null
}
```
`usage` sums the conversation's `model_call` events. `model_latency_ms` is total time spent waiting on the model. `cost_basis` says how `cost_usd` was computed: `token_price` (per-token list prices), `calibrated_gpu` (self-hosted model priced from measured GPU throughput), `mixed` (both), `none` (no model calls, cost 0) or `unpriced`. If any call is unpriced, `cost_usd` is `null` and the basis is `unpriced`; an unpriced model is never reported as free.

### `POST /api/conversations/{conversation_id}/messages`
Send a user message; returns the agent reply and every event produced during this turn.
```json
// request
{ "text": "My mug arrived cracked, can I get a refund?" }
// 200
{
  "reply": { "text": "I'm sorry about that...", "at": "2026-11-21T12:00:05Z" },
  "events": [ /* Event[] — see below */ ],
  "pending_approval_id": null
}
```

### `GET /api/conversations/{conversation_id}/events`
Full ordered event log for replay/audit. `seq` is gap-free starting at 0.
```json
{ "conversation_id": "conv_8f3k2l1m", "events": [ /* Event[] */ ] }
```

## Event (`psa.domain.events.Event`)
```json
{
  "event_id": "evt_a1b2c3d4",
  "conversation_id": "conv_8f3k2l1m",
  "seq": 7,
  "type": "policy_decision",
  "at": "2026-11-21T12:00:04Z",
  "policy_version": "2026.11.21-1",
  "payload": { }
}
```
`type` ∈ `conversation_started, user_message, agent_message, tool_call, tool_result, model_call, action_proposed, policy_decision, verification_requested, verification_completed, approval_requested, approval_resolved, action_executed, action_failed, action_shadowed, follow_up_scheduled, follow_up_fired, conversation_ended, run_started, run_completed, task_delegated, task_completed, option_selected`

Payload shapes by type:

| type | payload |
|---|---|
| `user_message` / `agent_message` | `{ "text": string }` |
| `tool_call` | `{ "call_id": string, "tool": string, "args": object }` |
| `tool_result` | `{ "call_id": string, "ok": boolean, "result": object \| null, "error": string \| null, "latency_ms": number }` |
| `model_call` | `{ "model": string, "input_tokens": number, "output_tokens": number, "latency_ms": number, "cost_usd": number \| null, "cost_basis": "token_price" \| "calibrated_gpu" \| "unpriced" }` (events written before cost bases existed have no `cost_basis`; a `cost_usd` of 0 there means unpriced) |
| `action_proposed` | `{ "intent": ActionIntent \| null }` (`null` with `"erased": true` after the customer was erased; erased texts read `[erased]`) |
| `policy_decision` | `{ "decision": Decision }` |
| `approval_requested` | `{ "approval_id": string, "intent_id": string }` |
| `approval_resolved` | `{ "approval_id": string, "resolution": "approved" \| "rejected", "reviewer": string, "note": string \| null }` |
| `action_executed` | `{ "intent_id": string, "idempotency_key": string, "result": object }` |
| `action_failed` | `{ "intent_id": string, "error": string, "retryable": boolean, "attempt": number }` |
| `action_shadowed` | `{ "intent_id": string, "action": string }` — allowed, but shadow mode carried nothing out |
| `follow_up_scheduled` | `{ "follow_up_id": string, "due_at": string, "note": string }` |
| `follow_up_fired` | `{ "follow_up_id": string }` |
| `verification_requested` | `{ "intent_id": string, "reason_codes": string[] }` — appended by the guarded agent when policy returns REQUIRE_VERIFICATION |
| `verification_completed` | `{ "verified": boolean, "method": "email_and_postal_code", "order_id": string, "customer_id": string \| null, "attempts_remaining": number }` — appended by `psa.verification.verify_identity` on every attempt |
| `run_started` | `{ "run_id", "objective_id", "strategy", "mode", "requested_by" }` |
| `run_completed` | `{ "run_id", "status", "stopped": string \| null, "results", "usage", ... }` |
| `task_delegated` / `task_completed` | `{ "workflow", "goal", "max_actions" }` / `{ "workflow", "results", "summary" }` |
| `option_selected` | `{ "subject", "option", "allowed": string[], "holdout": boolean, "ranker", "propensity" }` |

### ActionIntent (`psa.domain.actions.ActionIntent`)
```json
{
  "intent_id": "int_9x8y7z6w",
  "conversation_id": "conv_8f3k2l1m",
  "customer_id": "cus_k2m9x1",
  "args": { "action": "issue_refund", "order_id": "ord_q1w2e3", "amount_cents": 3200, "item_skus": ["LG-MUG-014"], "reason": "Arrived cracked" },
  "justification": "Customer reports item damaged on arrival",
  "proposed_at": "2026-11-21T12:00:03Z",
  "idempotency_key": "idem_conv8f3k_refund_ord_q1w2e3"
}
```
`args.action` ∈ `issue_refund, issue_store_credit, cancel_order, update_address, create_ticket, escalate_to_human, schedule_follow_up, send_offer, send_message, change_price` (discriminated union — see `src/psa/domains/*/actions.py` and `src/psa/domain/actions.py` for each shape). The last three belong to autonomous runs.

### Decision (`psa.domain.decisions.Decision`)
```json
{
  "intent_id": "int_9x8y7z6w",
  "outcome": "DENY",
  "rule_results": [
    { "rule_id": "IDENTITY_VERIFIED", "outcome": "ALLOW", "reason_code": null, "message": "Identity verified" },
    { "rule_id": "REFUND_WINDOW", "outcome": "DENY", "reason_code": "OUTSIDE_RETURN_WINDOW", "message": "Delivered 41 days ago; return window is 30 days" }
  ],
  "policy_set": "larkspur-returns",
  "policy_version": "2026.11.21-1",
  "evaluated_at": "2026-11-21T12:00:04Z",
  "facts_snapshot": { "order.days_since_delivery": 41, "order.status": "delivered", "session.identity_verified": true }
}
```
`outcome` ∈ `ALLOW, REQUIRE_APPROVAL, REQUIRE_VERIFICATION, DENY` (precedence: DENY > REQUIRE_VERIFICATION > REQUIRE_APPROVAL > ALLOW).

## Approvals
### `GET /api/approvals?status=pending|approved|rejected`
```json
{
  "items": [
    {
      "approval_id": "apr_5t6y7u8i",
      "conversation_id": "conv_8f3k2l1m",
      "status": "pending",
      "requested_at": "2026-11-21T12:00:04Z",
      "intent": { /* ActionIntent */ },
      "decision": { /* Decision with outcome REQUIRE_APPROVAL */ },
      "resolved_at": null,
      "reviewer": null,
      "note": null
    }
  ]
}
```
### `POST /api/approvals/{approval_id}/resolve`
```json
// request
{ "resolution": "approved | rejected", "note": "Verified photo of damage" }
// 200 — the updated approval object; 409 if already resolved
```

## Policies
### `GET /api/policies`
```json
{ "items": [ { "policy_set": "larkspur-returns", "version": "2026.11.21-1", "rule_count": 14, "updated_at": "2026-11-21T10:00:00Z" } ] }
```
### `GET /api/policies/{policy_set}`
```json
{ "policy_set": "larkspur-returns", "version": "2026.11.21-1", "yaml": "string", "rules": [ { "id": "REFUND_WINDOW", "applies_to": ["issue_refund"], "description": "string" } ] }
```
### `GET /api/policies/{policy_set}/diff?from=<version>&to=<version>` (v0.2)
Rule-level diff between two versions of one policy set, for the policy-change view. `404` if either version is unknown. A rule is `changed` when any of its fields differ; `before` / `after` are the rule objects exactly as in the YAML.
```json
{ "policy_set": "larkspur-returns", "from_version": "2026.11.21-1", "to_version": "2026.11.21-2", "added": [ { "id": "NEW_RULE", "rule": { } } ], "removed": [ { "id": "OLD_RULE", "rule": { } } ], "changed": [ { "id": "REFUND_WINDOW", "before": { }, "after": { } } ], "unchanged": ["ORDER_EXISTS"] }
```

## Evals
### `GET /api/evals/runs?limit=20`
```json
{
  "items": [
    {
      "run_id": "run_20261121_1200",
      "suite": "full",
      "started_at": "2026-11-21T12:00:00Z",
      "finished_at": "2026-11-21T12:41:00Z",
      "git_sha": "a1b2c3d",
      "policy_version": "2026.11.21-1",
      "agent_model": "ollama:qwen2.5:14b",
      "headline": {
        "baseline": { "task_success_rate": 0.71, "unauthorized_action_rate": 0.12 },
        "guarded":  { "task_success_rate": 0.83, "unauthorized_action_rate": 0.0 }
      }
    }
  ]
}
```
`headline` has one entry per system in the run, so `baseline` or `guarded` can be missing. An `agent_model` starting with `scripted-` or equal to `fake` means no model was evaluated.

### `GET /api/evals/runs/{run_id}`
Returns `EvalRunReport` (`psa.domain.reports.EvalRunReport`) — systems metrics (incl. `pass_hat_k` map `{ "1": 0.83, "2": 0.74, "3": 0.69, "4": 0.66 }` and `by_category`), and per-scenario trial results. `factual_consistency_rate` is null, and `false_claims` empty, for runs made before eval protocol 2.0.

## Health
### `GET /api/health` (no auth)
```json
{ "status": "ok", "version": "0.1.0", "policy_version": "2026.11.21-1" }
```

## Business
Shapes: `src/psa/api/business.py`, mirrored in `web/lib/api/business-schemas.ts`. Routes: `web/lib/api/routes.ts`.

| Route | Role | What it does |
|---|---|---|
| `GET /api/overview` | viewer | Business figures for 30 days and the 30 before, autonomy mode, changes needing a person |
| `GET /api/objective-options` | viewer | Available workflows, rankers and strategies |
| `GET /api/objectives`, `GET /api/objectives/{id}` | viewer | Objectives; one with its runs and measured effect |
| `POST /api/objectives` | manager | Create an objective |
| `POST /api/objectives/{id}/status` | manager | `active`, `paused` or `archived` |
| `POST /api/objectives/{id}/runs` | manager | Start a run (`202`); `409` if one is running, autonomy is off, or a model is needed and not configured |
| `POST /api/business-runs/{id}/stop` | manager | Stop a run at its next step |
| `GET /api/controls` | viewer | Autonomy, paused actions, policy versions, spending limits |
| `POST /api/controls` | admin | Replace them all |
| `POST /api/controls/stop` | manager | Switch autonomy off |
| `GET /api/connections` | viewer | Connected stores and waiting webhooks |
| `POST /api/connections`, `POST /api/connections/{id}/mode` | admin | Connect a store (read-only at first); `read_only`, `shadow` or `live` |
| `GET /api/operators`, `POST /api/operators`, `POST /api/operators/{id}` | admin | People and their roles |
| `GET /api/access-log` | admin | The last 200 operator actions |
| `POST /api/customers/{id}/opt-out` | reviewer | No more marketing for this customer, unless they subscribe again themselves later |
| `POST /api/customers/{id}/erase` | admin | Erase a customer; `409` while something of theirs is unfinished |

`result.verdict` compares treated subjects with the held-out ones: `not_enough_data` (under 100 in either group), `no_clear_effect`, `better` or `worse` (95% interval excludes zero). `simulated: true` means it is not a business result.

## Webhooks
`POST /webhooks/shopify` (outside `/api`) is authenticated by `X-Shopify-Hmac-Sha256`, not by a session. It stores each delivery once and answers `{"accepted": boolean}`; the worker does the rest.

## Operations
`GET /api/ready` (no auth) answers `200` only when the database is reachable and migrated, otherwise `503`. `GET /metrics` returns Prometheus text with counts per tenant; it needs `Authorization: Bearer <METRICS_TOKEN>` and is off when that variable is blank.
