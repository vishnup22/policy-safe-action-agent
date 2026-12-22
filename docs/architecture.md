# Architecture

How the platform is put together today. The roadmap and the reasons behind decisions are in [PLAN.md](../PLAN.md); the HTTP contract is in [contracts/api.md](contracts/api.md).

## The one path to a change

Customer chats, autonomous runs, approvals and MCP clients all end in the same place. Nothing else can change money, orders, prices or messages.

```mermaid
flowchart TD
    C[Customer chat] --> SA[Agent<br/>LLM + read tools]
    O[Objective<br/>schedule or operator] --> RUN[Autonomous run<br/>rules, one agent, or supervisor + specialists]
    MCP[MCP client] --> SVC
    SA -->|proposes| SVC[ActionService]
    RUN -->|picks an allowed option| SVC
    SVC --> R[Refresh connected record<br/>lock customer or order]
    R --> K[Controls<br/>kill switch, paused actions, connection mode]
    K --> P[Policy engine<br/>versioned YAML]
    DB[(Postgres<br/>system of record)] -->|facts| P
    P -->|ALLOW| L[Spending limits]
    P -->|REQUIRE_APPROVAL| Q[Operator approves]
    P -->|REQUIRE_VERIFICATION / DENY| SA
    Q -->|policy checked again| L
    L --> G[Single-use grant]
    G --> X[Executor<br/>idempotency key = outbox row]
    X --> EXT[Stripe test mode, Shopify dev store,<br/>message gateway]
    X --> DB
    W[Worker] -->|reconciles unknown results| X
    SVC & X & RUN & Q --> EV[(Append-only event log)]
    EV --> OUT[Replay, audit, outcome ledger]
```

What each step guarantees:

| Step | Guarantee |
|---|---|
| Lock | Two actions on one order, or two credits for one customer, are decided one after the other |
| Policy | Uses database facts only. An unknown fact, action or version is refused |
| Limits | Rolling caps per business, counted with everything already granted |
| Grant | Written with the decision, bound to a hash of the exact request, consumed once in the transaction that claims the idempotency key |
| Executor | No database transaction is open while an external system or model is called |
| Unknown result | A timeout leaves the change `pending`, blocks other changes to that record, and is looked up by key before anything is sent again |
| Event log | A trigger refuses updates and deletes. Replaying a decision from its recorded facts must give the same result |

## Packages

| Package | Responsibility | May depend on |
|---|---|---|
| `domain` | Shared contracts, no logic | nothing |
| `core` | How a business domain registers actions, facts and workflows | `domain` |
| `policy` | Rules, facts, evaluation, replay. Pure | `core` |
| `executor` | Grants, controls, execution, approvals, reconciliation | `policy`, `store` |
| `domains/ecommerce`, `domains/growth` | The two shipped domain packs | `core`, `tools` |
| `agent`, `llm` | Customer-service agent and model adapters | `policy`, `tools` |
| `autonomy` | Objectives, budgets, runs and the three strategies | `executor`, `decisioning` |
| `decisioning` | Rankers, outcome ledger, business figures | `store` |
| `integrations/shopify` | GraphQL client, webhooks, sync, writes | `store`, `tools` |
| `store` | Models, event log, tenant sessions, encryption | `domain` |
| `runtime`, `scheduler`, `api` | Wiring: conversations, the worker, HTTP | everything |

A domain registers a `DomainPack` (`core/registry.py`): argument models, handlers, locks, facts and workflows. `tests/domain/test_second_domain.py` builds an appointments business from those contracts alone; if it ever needs a change in core code, the core has stopped being domain-independent.

## Autonomous runs

An objective names workflows (`retention`, `revenue`, `profitability`, `operations`), a strategy, a ranker, a budget and a holdout share. For each subject:

1. The workflow lists options from the database, always including doing nothing.
2. Policy evaluates each option. Only allowed ones remain.
3. A share of subjects is held out at random and left alone.
4. A ranker or an agent picks one of the remaining options by id. It cannot write arguments.
5. The choice goes through the path above and is checked again.

| Strategy | Who picks | When to use it |
|---|---|---|
| `rules` | A ranker | Default. No model, no cost |
| `single` | One agent sees every option | When judgement beats a ranking |
| `supervisor` | A supervisor splits the budget between one specialist per workflow | Only where it measurably beats `single` |

Rankers are `rules`, `random`, `average` and `contextual` (a linear Thompson-sampling bandit). They see allowed options only, so learning can change which permitted thing happens, never what is permitted.

**Outcomes.** Each treatment or holdout gets one entry after 30 days: orders placed, margin, and what the offer cost. An objective is `better` or `worse` than doing nothing only when the 95% interval excludes zero with at least 100 subjects in both groups. Results stay flagged as simulated while messages go to the simulator.

## Tenants

Every tenant's rows carry `tenant_id`. Request handlers and the worker use sessions that switch to the unprivileged `psa_app` role and name the tenant; Postgres row-level security does the rest, so a forgotten filter returns nothing rather than someone else's data. Sign-in, tenant setup, webhooks' first lookup and metrics use owner sessions. Identifiers are unique across tenants.

## Shopify

Development stores only; the adapter asks Shopify and refuses others. Webhooks are verified, stored once and answered immediately. They carry an id, not data: the worker always fetches the current record. A connection starts `read_only`, then `shadow` (decide and record) and `live` are chosen by an administrator. Facts older than two minutes are refreshed before a decision, and a failed refresh refuses the action.
