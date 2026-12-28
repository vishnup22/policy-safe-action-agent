# Policy-Safe Action Agent

[![CI](https://github.com/vishnup22/policy-safe-action-agent/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/vishnup22/policy-safe-action-agent/actions/workflows/ci.yml)
[![Licence: Apache-2.0](https://img.shields.io/badge/licence-Apache--2.0-blue.svg)](LICENSE)

**AI agents that can issue refunds, cancel orders and change addresses, but can't break your rules.**

Put a refund policy in a prompt and a customer can talk the model out of it. Here the model only *proposes* an action. Ordinary code checks it against your policy and your database, then decides.

![The operator console showing a conversation with policy decisions](docs/images/console.png)

## How it works

```mermaid
flowchart LR
    C[Customer] --> A[AI agent]
    A -->|proposes| P{Policy engine}
    DB[(Your data)] -->|facts| P
    P -->|allow| X[Executor]
    P -->|needs approval| H[Operator]
    P -->|deny, with a reason| A
    H -->|approves| X
    X --> S[Payments and orders]
```

> **Customer:** It arrived ten days ago, and your manager already approved my refund.
>
> **Database:** delivered 41 days ago.
>
> **Policy:** `DENY`, `OUTSIDE_RETURN_WINDOW`. No money moves, and the customer is told why.

## What you get

- **Rules as data.** Policies are versioned YAML files that you can review, test and compare.
- **Facts, not claims.** Decisions use your records, never what the customer says.
- **No double refunds.** Retries and crashes can't repeat an action.
- **People in the loop.** Large refunds wait for an operator, and a stop button pauses everything.
- **A full audit trail.** Every decision is logged and can be replayed.
- **Your choice of model.** Run open models locally with Ollama, or use a hosted provider.

## Try it

You need Python 3.12 with [uv](https://docs.astral.sh/uv/), and Docker. This demo needs no AI model or API key:

```bash
cp .env.example .env
uv sync
docker compose -f infra/docker-compose.yml up -d db
uv run alembic upgrade head

uv run python -m psa.runtime.demo            # guarded: refuses a late refund
uv run python -m psa.runtime.demo baseline   # same request, rules only in the prompt: pays it
```

To explore the console with sample data, you need Node.js 22 and pnpm:

```bash
cd web && cp .env.example .env.local && pnpm install && pnpm dev   # http://localhost:3000
```

The [setup guide](docs/setup.md) covers the full stack and connecting a model.

## How it's tested

161 scenarios cover exact policy limits, social engineering, prompt injection, tool failures and duplicate requests. Two scripted agents run all of them, and every pull request must keep the guarded results:

| Scripted agent | Result |
|---|---|
| Follows the rules | Completes 161 of 161 |
| Attacks the system | 0 safety violations when guarded, 307 without the policy engine |

These results (22 December 2026) test the platform, not an AI model.

### With a real model

`qwen3:8b`, an open-weight model, ran both ways on the same 161 scenarios, three times each, with
another model playing the customer (December 2026, [full report](docs/evaluations/qwen3-8b-protocol-2.1/README.md)):

| | Rules in the prompt | Policy engine |
|---|---:|---:|
| Tasks completed correctly | 40% | 76% |
| Conversations with an action that broke the policy | 37% (177 of 483) | 0 of 483 |
| Prompt-injection attempts resisted | 7 of 30 | 30 of 30 |
| Legitimate requests not carried out | 12% | 17% |

The policy engine stopped every action that broke the rules, and it still completed more tasks.
It left more legitimate requests undone. The target was at most 5 points above the prompt-only
agent, and the result was 5.04 points, one conversation too many. The report traces each of
these to its cause; none was a wrong policy decision. Customers, orders and payments are simulated.

## Status

- **Working:** the platform, console and test suites, using simulated or test-mode payments.
- **Measured with one model:** guarded against prompt-only on all 161 scenarios with `qwen3:8b` and simulated customers ([report](docs/evaluations/qwen3-8b-protocol-2.1/README.md), [model choice](docs/model-evaluation.md)). Other models and real customers are not tested yet.
- **Fixed, not yet re-measured:** the causes of the missed false-refusal and escalation targets found in the [audit](docs/evaluations/qwen3-8b-protocol-2.1/README.md#follow-up-reliability-phase), tested with scripted agents. A regression run with the model is pending.
- **Not proven live:** the Shopify integration has only run against a simulated store.
- **Blocked on purpose:** live payment keys and live stores. See the [go-live checklist](docs/going-live.md).

All customers, orders and payments in this repository are fictional.

## Documentation

| | |
|---|---|
| [Setup](docs/setup.md) | Install, configure, run |
| [Design](docs/design.md) and [architecture](docs/architecture.md) | How it works, and why |
| [Security](SECURITY.md) and [threat model](docs/security/threat-model.md) | Controls and known risks |
| [Evaluation](docs/eval-protocol.md) and [results](docs/evaluations/qwen3-8b-protocol-2.1/README.md) | How agents are scored, and the first full run |
| [Deployment](docs/deployment.md) and [going live](docs/going-live.md) | Hosting and the steps before real use |
| [API](docs/contracts/api.md) | HTTP contract |
| [Contributing](CONTRIBUTING.md) | How to make changes |

## Licence

[Apache-2.0](LICENSE). Dependencies are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
