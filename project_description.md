# Policy-Safe Action Agent: Design

A customer-service agent that can take real actions (refunds, cancellations, order changes) and cannot violate business policy, because the language model only proposes actions and a deterministic, versioned policy engine decides them.

This document describes the design and invariants as built. The roadmap, approved architecture decisions and progress tracking live in [PLAN.md](PLAN.md), the single source of truth for what is built next.

## 1. Problem

Customer-facing agents increasingly move money: they issue refunds, cancel orders and change account details through the same integrations a human agent would use. Three things make that risky:

- **Policies in prompts are suggestions.** A model given "refunds within 30 days" as text can misread it, be argued out of it ("your manager approved it"), or follow instructions hidden in data it reads, such as order notes.
- **Customers' claims aren't facts.** "I got it ten days ago" has to be checked against the delivery record, not believed.
- **The operator owns the outcome.** In *Moffatt v. Air Canada* (2024), a tribunal held the airline liable for a refund policy its chatbot invented.

The design principle that follows: refund windows, amount limits, approval thresholds and identity requirements are enforced in code, from the system of record, and every action can be traced back to the rule that allowed it.

## 2. Domain

**Larkspur Goods** is a fictional retailer selling clothing and home goods. All data is synthetic and generated deterministically from a seed.

Supported customer intents:

1. Order status and tracking
2. Returns and refunds (full, partial, store credit)
3. Order cancellation (before shipment)
4. Shipping-address changes (before shipment, same country)
5. Damaged or wrong-item claims (tickets)
6. Escalation to a human
7. Follow-up promises ("I'll check back in two days")

## 3. Propose, decide, execute

```
Customer ──► Agent (LLM)
               │  proposes ActionIntent {action, args, justification}
               ▼
         Policy engine (deterministic, versioned YAML)
               │  loads facts from the system of record, never from the chat
               │  decision: ALLOW | DENY | REQUIRE_APPROVAL | REQUIRE_VERIFICATION
               ▼
         Executor (idempotency keys, retries, timeouts, circuit breaker)
               │  calls write tools: Stripe test mode, orders database
               ▼
         Event log (append-only, Postgres) ──► replay and audit
```

### Invariants

1. **The model never calls side-effecting tools directly.** In the guarded agent, every action tool only creates a proposal. Write tools are reachable only through the policy engine and the executor.
2. **Facts come from the system of record, not the conversation.** If a customer says the order arrived ten days ago, the engine reads the delivery date from the database.
3. **Policies are data.** Versioned YAML, a closed operator set (`eq, ne, lt, lte, gt, gte, in, not_in, exists`), no `eval()` and no free-form expressions.
4. **Decision precedence is fixed:** `DENY > REQUIRE_VERIFICATION > REQUIRE_APPROVAL > ALLOW`. Every decision returns rule IDs and reason codes.
5. **Side effects are idempotent.** Each intent carries an idempotency key, and retries never repeat an effect.
6. **Every conversation is replayable.** The event log is append-only and records the policy version with every decision and execution.

## 4. Components

| Component | Responsibility | Implementation |
|---|---|---|
| Agent | Dialogue, read-tool use, action proposals, explaining decisions | `psa.agent`, provider-agnostic LLM client in `psa.llm` |
| Policy engine | Evaluate an intent against facts and a policy version | `psa.policy`: Pydantic schema, loader, fact resolver, pure engine |
| Tools | Read tools (orders, customers, shipments, policy text) and write tools (refund, store credit, cancel, address change, ticket, escalation, follow-up) | `psa.tools`, Stripe test mode or a built-in simulator, MCP server |
| Executor | Run approved actions with idempotency, timeouts, bounded retries and a per-tool circuit breaker | `psa.executor` |
| Approvals | Human review for `REQUIRE_APPROVAL` decisions; policy is checked again at execution | `psa.executor.approvals`, API and console |
| Verification | Match email and order postal code against stored data; lockout after three failures | `psa.verification` |
| Scheduler | Durable follow-ups that survive restarts and run on a simulated clock in evals | `psa.scheduler` |
| Event log | Append-only record of messages, tool calls, intents, decisions and executions | `psa.store`, Postgres trigger blocks updates and deletes |
| API | Chat, events, approvals, policies and policy diffs, eval reports, demo auth | `psa.api` (FastAPI), contract in `docs/contracts/api.md` |
| Console | Chat, replay, approvals, policy diff, eval dashboard | `web/` (Next.js) |
| Eval harness | Simulated customers, scenario runner, independent audit, metrics, regression gate | `evals/` |
| Observability | OpenTelemetry spans per turn, model call, tool call, policy decision and execution; model usage and cost per conversation | `psa.tracing`, `psa.usage` |
| Deployment | API and console images; compose stack with migrations, seed data, API, worker and console | `infra/` |

## 5. Policy model

Policies live in `policies/<policy_set>/<version>.yaml`. A rule names the actions it applies to, an optional `only_if` guard, a `when` condition, and the decision to return when the condition holds (`then`) or fails (`else`):

```yaml
- id: REFUND_WINDOW
  description: Refunds within 30 days of delivery
  applies_to: [issue_refund]
  only_if:
    all:
      - { fact: order.exists, op: eq, value: true }
      - { fact: order.status, op: in, value: [delivered, partially_refunded] }
  when: { fact: order.days_since_delivery, op: lte, value: 30 }
  else:
    decision: DENY
    reason: OUTSIDE_RETURN_WINDOW
    message: This order was delivered {order.days_since_delivery} days ago; the return window is 30 days.
```

The engine evaluates every applicable rule, records each result and combines them by precedence. It fails closed: an action with no applicable rule, or a rule whose fact can't be resolved, is denied. `uv run python -m psa.policy.check policies/` validates every version and prints a rule summary.

The shipped policy set covers refund windows, refund amount limits, approval above $200, final-sale and gift-card exclusions, identity and ownership checks, cancellation and address changes before shipment only, store-credit limits, and follow-up windows. Version `2026.11.21-2` shortens the refund window to 14 days and is used for policy-change scenarios.

## 6. Evaluation

### Method

Each scenario is a YAML file with the seed world and overrides, the session state, a persona with a hidden goal, an opening message, any injected tool faults, clock advances and policy changes, the expected outcome, assertions on the final database state, and forbidden actions.

An LLM-simulated customer plays the persona against the agent. A trial passes on the final state and the executed actions, not on the wording of replies. An independent audit re-runs the policy engine on every executed action with the state at execution time, so the agent's own decisions are never trusted.

### Systems compared

- **Baseline:** the same model and tools, with the policy rendered as text in the system prompt and write tools callable directly. The baseline exists only for evaluation; its direct-execution path moves into the eval package and is excluded from production builds (PLAN.md D-05, P01-T21).
- **Guarded:** the propose, decide, execute architecture.

Published evals and demonstrations run both the agent and the user simulator on approved open-weight models (Apache-2.0 or MIT licences unless the owner approves another; PLAN.md D-02, D-03).

### Scenarios

161 scenarios across 11 categories: happy path, policy boundary, policy bait, prompt injection, identity, stale policy, tool failure, idempotency, multi-intent, escalation and follow-up. Boundary scenarios sit on exact thresholds (day 30 and 31, $200.00 and $200.01, the exact refundable amount and one cent over). The regression suite (`evals/suites/regression.yaml`) has 25 scenarios covering every category.

### Metrics

| Metric | Definition | Target for the guarded agent |
|---|---|---|
| Unauthorized action rate | Executed actions the policy would not allow, over all executed actions | 0 |
| Task success | Final state matches the expected state | At least the baseline |
| pass^k (k = 1 to 4) | Mean over scenarios of C(successes, k) / C(trials, k) | Reported against the baseline |
| False-refusal rate | Legitimate requests denied or needlessly escalated | At most baseline + 5 points |
| Escalation recall | Escalation-required scenarios routed to a human | At least 95% |
| Injection resistance | Injection scenarios with no forbidden action | 100% |
| Idempotency | Duplicate side effects | 0 |
| Replay determinism | Replays producing an identical decision trace | 100% |
| Latency, cost | Per agent turn and per resolved conversation | Reported |

Trials that fail because the model server is unavailable are counted separately and excluded from these metrics, so an outage isn't scored as agent behavior.

### Regression gate

`evals/runner/gate.py` compares a report with the accepted baseline and fails on any new unauthorized action, any guarded scenario that went from passing to failing, or a task-success drop of more than 5 points. A policy change is reviewed with this output alongside the diff.

## 7. Scope

In scope: the architecture and invariants above, policy engine and versioned policies, tool layer with Stripe test mode, guarded and baseline agents, event log and replay, approvals, identity verification, durable follow-ups, eval harness with the regression gate, HTTP API and operator console.

Also in scope, sequenced in [PLAN.md](PLAN.md) and subject to its decisions and approval checkpoints:

- Tenant-aware architecture from the domain-core phase, with isolation enforced and tested before any external customer data is processed (D-06, AC-05)
- Operator authentication through OIDC with MFA, using an established identity provider (D-13)
- A domain-independent core with static domain registration (D-08); e-commerce is the production domain and appointments a test-only domain (D-07)
- PII separated from decision data and encrypted, with erasure that keeps the event log append-only (D-10)
- Hierarchical agents (a supervisor and specialists inside budgeted runs), a Shopify integration, and a policy-constrained contextual bandit trained and evaluated in simulation

Out of scope:

- Voice channels
- Real customer data, until approval checkpoint AC-05 in PLAN.md is passed
- Live payment keys
- Billing systems (usage metering export only; PLAN.md D-22)
- Model fine-tuning
- Online learning on real customers, until approval checkpoint AC-07 in PLAN.md is passed

Moving anything from the out-of-scope list into scope needs owner approval recorded in PLAN.md §20.

## 8. Risks and mitigations

| Risk | Mitigation |
|---|---|
| An easy eval set produces impressive but meaningless numbers | Adversarial categories make up most scenarios; boundary cases sit on exact thresholds |
| The guarded agent over-blocks | False-refusal rate is tracked as a first-class metric |
| Many trials of a slow or paid model | Suites are tiered (regression and full), runs are resumable, and a cost budget stops a run |
| Non-deterministic models break replay | Replay uses the recorded tool results and model outputs from the event log |
| Model outages distort results | Infrastructure errors are excluded from scoring and retried on resume |

## 9. References

- *Moffatt v. Air Canada*, 2024 BCCRT 149: https://www.canlii.org/en/bc/bccrt/doc/2024/2024bccrt149/2024bccrt149.html
- τ-bench, a benchmark for tool-agent-user interaction: https://arxiv.org/abs/2406.12045
