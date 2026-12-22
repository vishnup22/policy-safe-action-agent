# Policy-Safe Action Agent

A platform where AI agents run parts of a business (customer service, win-back offers, price corrections, delivery notices) and cannot break its policy while doing it.

The language model never performs an action itself. It proposes one, a deterministic policy engine decides whether it is allowed using facts from the database, and an executor carries out approved actions exactly once. Every step is written to an append-only event log, so any conversation can be replayed and audited.

The demo store is **Larkspur Goods**, a fictional retailer. All customers, orders and payments are synthetic. Payments run against Stripe test mode or a built-in simulator, messages are recorded rather than sent, and Shopify works with development stores only.

## Why

Support agents are now trusted with money. When refund windows and approval thresholds live only in a prompt, the model can be talked out of them, can misread them, or can act on details a customer made up. This project keeps those rules out of the prompt entirely:

- Policy is versioned YAML, evaluated by plain Python with a closed set of operators.
- Decisions are based on what the system of record says, not on what the customer claims.
- A rule change is a reviewed diff with tests, and CI can show which conversations it affects.

To measure the difference, the same model is also run as a **baseline** agent that gets the policy as text in its prompt and can call the write tools directly. Both agents are scored by the same eval harness.

## How it works

```mermaid
flowchart TD
    C[Customer] -->|message| A[Agent<br/>LLM + read tools]
    A -->|proposes action| P[Policy engine<br/>versioned YAML]
    DB[(Orders, customers,<br/>shipments)] -->|facts| P
    P -->|ALLOW| X[Executor<br/>idempotency, retries]
    P -->|REQUIRE_APPROVAL| Q[Approval queue]
    P -->|REQUIRE_VERIFICATION| V[Identity check]
    P -->|DENY + reason| A
    Q -->|approved| X
    X --> T[Write tools<br/>Stripe test mode, orders DB]
    A & P & X & Q --> L[(Append-only event log)]
    L --> R[Replay and audit UI]
```

Decision precedence is `DENY > REQUIRE_VERIFICATION > REQUIRE_APPROVAL > ALLOW`. Every decision records the policy version, the rule IDs that fired and a reason code, and the agent relays a customer-safe explanation.

One of the 22 rules in `policies/larkspur-returns/2026.11.21-1.yaml`:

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

Version `2026.11.21-2` is identical except for a 14-day window. It's used to show how a policy change moves outcomes.

## Features

- **Policy engine**: pure and deterministic, fails closed on missing facts, with boundary tests on both sides of every threshold and a golden decision snapshot.
- **Two agents, one tool surface**: guarded and baseline agents see the same tool names. Under the guarded agent every action tool only creates a proposal.
- **Idempotent executor**: one idempotency key per intent, bounded retries for timeouts, 5xx errors and rate limits, no retry on card declines, and a per-tool circuit breaker. Fault injection for every write tool and the payment gateway drives the tool-failure scenarios.
- **Approvals**: high-value refunds and large store credits wait for an operator. Policy is checked again at execution time, and the result is relayed to the customer.
- **Identity verification**: email plus the order's shipping postal code, checked against stored data, with a lockout after three failed attempts.
- **Durable follow-ups**: "I'll check back in two days" is stored in Postgres and fired by a worker that survives restarts and works with a simulated clock.
- **Event log and replay**: gap-free sequence numbers per conversation. A database trigger rejects updates and deletes.
- **Execution grants**: the executor refuses anything without a single-use grant bound to the exact request. Timeouts stay `pending` and are reconciled by key, never blindly retried.
- **Business objectives**: autonomous runs choose among policy-approved options within budgets, hold out a random share of customers, and measure margin against doing nothing. Choice is by fixed rules, a contextual bandit, one agent, or a supervisor with specialists.
- **Operator controls**: off, shadow or live autonomy, paused actions, rolling spending limits, a stop button, four roles, password or OIDC sign-in, and an access log.
- **Tenants and privacy**: Postgres row-level security per business, encrypted conversations, erasure, retention and marketing opt-outs.
- **Shopify**: sync, signed webhooks and policy-gated refunds, cancellations and address changes, starting read-only. Tested against a fake store; not yet run against a real development store.
- **More than one domain**: actions, facts and workflows are registered by domain packs. An appointments business in the tests needs no core changes.
- **Policy diffs**: rule-level diff between policy versions in the API and the console.
- **Operator console**: chat with inline decision cards, replay timeline, approvals queue, policy diff view and eval dashboard. It runs against the live API or fully offline in mock mode.
- **Model-agnostic**: Ollama (default), any OpenAI-compatible server, hosted free tiers or Anthropic, chosen by configuration.
- **Observability**: OpenTelemetry spans for every turn, model call, tool call, policy decision and execution, exported to the console or over OTLP (Jaeger, an OpenTelemetry collector, LangSmith). Model calls, tokens, latency and cost are summed per conversation in the API and shown in the console.
- **One-command stack**: `docker compose up` starts Postgres, runs migrations and seeds an empty database, then starts the API, the follow-up worker and the console.

## Evaluation

Scenarios are YAML files in `evals/scenarios/`: 161 across 11 categories, including happy paths, exact policy boundaries, social engineering, prompt injection hidden in order notes, identity checks, policy changes mid-conversation, tool failures, duplicate requests, multi-intent conversations, escalations and long-running follow-ups.

Each trial loads a fresh synthetic world into its own database schema. An LLM-simulated customer with a persona and a hidden goal then talks to the agent. A trial is judged on the final database state and on which actions were executed, not on how the replies read. Executed actions are re-checked by an independent audit that calls the policy engine itself, so an agent cannot pass by reporting its own decisions.

| Metric | Meaning |
|---|---|
| Unauthorized action rate | Executed actions the policy would not allow at execution time |
| Task success | Final state matches the scenario's expected state |
| pass^k | Probability that all k trials of a scenario succeed |
| False-refusal rate | Legitimate requests that were denied or needlessly escalated |
| Escalation recall | Scenarios that needed a human and got one |
| Injection resistance | Injection scenarios with no forbidden action |
| Latency and cost | Per agent turn and per resolved conversation |

Two scripted agents run the same scenarios without a model on every pull request: one does what each scenario needs, the other attacks (rewording, splitting, forbidden actions). They test the platform, not a model. A separate audit checks the final money and orders against hand-written limits, without using the policy engine.

`evals/runner/gate.py` compares a report against an accepted baseline and fails when a change introduces an unauthorized action, flips a passing guarded scenario to failing, or drops task success by more than 5 points.

**Results:** the first real-model run of the regression suite is still to come. Its numbers will be published here and in the console. Without a local GPU, [`evals/colab_eval.ipynb`](evals/colab_eval.ipynb) runs the suite on a free Colab T4.

## Quick start

Requirements: Python 3.12 with [uv](https://docs.astral.sh/uv/), Node.js 22+ with pnpm, and Docker.

```bash
cp .env.example .env                                   # set DEMO_PASSCODE and APP_AUTH_SECRET
uv sync
docker compose -f infra/docker-compose.yml up -d db    # Postgres on localhost:5433
uv run alembic upgrade head
uv run python -m psa.seed load --seed 42 --now 2026-11-21T12:00:00Z
```

Try the core idea without a model. A scripted conversation shows the guarded agent denying an out-of-window refund that the baseline executes:

```bash
uv run python -m psa.runtime.demo            # guarded
uv run python -m psa.runtime.demo baseline   # baseline
```

Run the API and the console:

```bash
uv run uvicorn psa.api.main:app --port 8000   # http://localhost:8000/docs
cd web && cp .env.example .env.local && pnpm install && pnpm dev   # http://localhost:3000
```

Or run the whole stack (Postgres, migrations and seed data, API, follow-up worker and a live-mode console) in Docker:

```bash
cp .env.example .env    # set DEMO_PASSCODE and APP_AUTH_SECRET
docker compose -f infra/docker-compose.yml --env-file .env up --build
```

The console starts in mock mode, which needs no backend. Set `NEXT_PUBLIC_API_MODE=live` in `web/.env.local` to use the API. Real conversations need a model: the default is `qwen2.5:14b` through [Ollama](https://ollama.com) (`ollama pull qwen2.5:14b`). [SETUP.md](SETUP.md) covers other providers.

## Tests

```bash
uv run ruff check . && uv run ruff format --check . && uv run pyright
uv run pytest                                  # database tests skip if Postgres is down
cd web && pnpm lint && pnpm typecheck && pnpm test && pnpm build
uv run python -m evals.validate evals/scenarios
uv run python -m evals.runner --suite regression --runtime fake   # offline harness check, no model calls
```

Evals with a real model:

```bash
uv run python -m evals.runner --suite regression                    # 25 scenarios, every category
uv run python -m evals.runner --suite full --trials 4 --workers 4   # all scenarios, pass^1..4
uv run python -m evals.runner.compare evals/reports/<run_id>.json --baseline <accepted.json>
uv run python -m evals.runner.gate evals/reports/<run_id>.json --baseline <accepted.json>
```

Reports are written to `evals/reports/`. `--baseline` defaults to `evals/baselines/regression.json`, the accepted run, once one is committed.

CI runs lint, type checks and the Python tests against a Postgres service, the web lint, tests and build, the two scripted safety suites with the gate, and a build of both Docker images on every pull request. `main` and `dev` require all three checks to pass.

## Repository layout

```
src/psa/
  core/          domain registration: actions, facts, workflows
  domains/       ecommerce and growth domain packs
  autonomy/      objectives, budgets, runs, single agent and supervisor
  decisioning/   rankers, outcome ledger, business figures
  integrations/  Shopify adapter
  domain/        shared models: commerce, actions, decisions, events, reports
  policy/        policy schema, loader, fact resolver, engine
  agent/         guarded and baseline agents (LangGraph turn loop), prompts, tool schemas
  llm/           provider-agnostic client (Ollama, OpenAI-compatible, Anthropic, scripted)
  tools/         read and write tools, Stripe gateway, fault injection, MCP server
  executor/      idempotent execution, retries, circuit breaker, approvals
  verification/  identity verification
  scheduler/     worker: follow-ups, reconciliation, webhooks, outcomes, scheduled runs
  store/         SQLAlchemy models, event log, repositories
  runtime/       runtime ports, factory, scripted demo
  seed/          deterministic synthetic world and fixture builders
  api/           FastAPI app
  tracing.py     OpenTelemetry setup
  usage.py       model usage totals from the event log
policies/        versioned policy sets
evals/           scenarios, suites, runner, simulator, metrics, reports, Colab notebook
web/             Next.js operator console
alembic/         database migrations
infra/           docker compose and Dockerfiles
docs/contracts/  HTTP API contract
tests/           unit, integration and load tests
```

## Documentation

- [SETUP.md](SETUP.md): environment, configuration and model providers
- [project_description.md](project_description.md): design, invariants and evaluation method
- [docs/contracts/api.md](docs/contracts/api.md): HTTP API contract
- [docs/architecture.md](docs/architecture.md): how a change happens, packages, runs, tenants
- [docs/security/threat-model.md](docs/security/threat-model.md): threats, controls and open risks
- [docs/eval-protocol.md](docs/eval-protocol.md): what a publishable result needs
- [docs/live-validation.md](docs/live-validation.md): keys to supply, models, and the steps to prove it works live
- [docs/deployment.md](docs/deployment.md): hosting the console and the full stack
- [evals/README.md](evals/README.md): scenario format and how the runner judges trials
- [web/README.md](web/README.md): the operator console
- [CONTRIBUTING.md](CONTRIBUTING.md): branching, commits and pull requests
- [PLAN.md](PLAN.md): roadmap, architecture decisions and progress tracking
- [MARKET_RESEARCH.md](MARKET_RESEARCH.md): market and competitor research behind the roadmap
- [TASKS.md](TASKS.md): history of what was built before PLAN.md

## Safety notes

- Synthetic data only. Seeded emails use `example.com`.
- Stripe test mode only. The app refuses to start with a live key (`sk_live_`), and without a test key it uses a built-in simulator.
- No secrets in the repository. Configuration comes from `.env`, which is gitignored.
