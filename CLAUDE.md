# CLAUDE.md

Guidance for coding agents working in this repository. Keep it consistent with `AGENTS.md`.

- Design, invariants and evaluation method: `project_description.md`
- **Roadmap, decisions and progress tracking: `PLAN.md`** (single source of truth; read §21 before starting work)
- How the system fits together: `docs/architecture.md` · Threats and controls: `docs/security/threat-model.md`
- Market context: `MARKET_RESEARCH.md` · History of what was built before PLAN.md: `TASKS.md` · Environment: `SETUP.md` · Workflow: `CONTRIBUTING.md` · Overview: `README.md`

## What this is
**Policy-Safe Action Agent**: a platform where agents run parts of a business but cannot violate its policy. It has a customer-service agent for a fictional retailer (Larkspur Goods) that can issue refunds, cancel orders and change addresses, and autonomous runs that pursue business objectives (retention, revenue, profitability, operations). The LLM only *proposes* actions; a deterministic, versioned policy engine *decides*; an executor runs approved actions idempotently; everything is logged and replayable.

Measured results (baseline vs guarded) matter more than features.

## Architecture invariants (never break these)
1. The LLM **never calls side-effecting tools directly**. In the guarded agent, every action tool the model sees (`issue_refund`, …, or the generic `propose_action`) only creates a *proposal*; write tools are reachable only through the policy engine and executor. The baseline sees the same tool names but executes directly. That difference is the experiment.
2. Policy decisions use **facts from the system of record** (DB / tool results), never claims made in the conversation.
3. Policies are **versioned YAML data** in `policies/`, evaluated with a closed operator set. No `eval()`, no `exec()`, no free-form expressions, no policy logic in prompts for the guarded agent.
4. Decision precedence: `DENY > REQUIRE_VERIFICATION > REQUIRE_APPROVAL > ALLOW`. Every decision returns rule IDs and reason codes.
5. Every side-effecting action carries an **idempotency key**; retries must never duplicate effects.
6. The **event log is append-only**. Every message, tool call/result, intent, decision and execution is recorded with the policy version. Replay must reproduce the decision trace exactly.

If a task seems to require breaking an invariant, stop and ask.

`PLAN.md` §5.3 adds architectural rules (R1–R13, e.g. execution grants, no DB transaction during model calls, unguarded execution only in the eval profile) that take effect as their work packages land. They extend these invariants and never relax them.

## Layout
```
src/psa/
  core/          registry.py (DomainPack, ActionSpec: how a domain plugs in), workflow.py
  domains/       ecommerce/ and growth/ packs: actions, facts, workflows
  domain/        shared contracts (commerce, actions, decisions, events, reports, verification); change with care
  clock.py       Clock protocol: SystemClock / SimulatedClock
  policy/        schema (Pydantic v2), loader, fact resolver, engine, replay, `check` CLI
  agent/         guarded and baseline agents, prompts, tool schemas
  llm/           provider-agnostic client: ollama, openai-compatible, anthropic, scripted
  tools/         read/write tools, Stripe gateway, fault injection, MCP server
  executor/      service.py (the only way to act), grants, controls, idempotent execution, approvals, reconciler
  autonomy/      objectives, run budgets, option allocation, rules/single/supervisor strategies
  decisioning/   rankers, outcome ledger, business KPIs
  integrations/  external.py (gateways), shopify/ (client, webhooks, sync, writes)
  verification/  identity verification service
  scheduler/     worker.py: follow-ups, reconciliation, webhooks, outcomes, scheduled runs, retention
  store/         SQLAlchemy models, event log, tenant sessions (row-level security), vault (encryption)
  runtime/       runtime ports, factory, scripted demo
  seed/          deterministic synthetic world generator, fixture builders, loader
  api/           FastAPI app: chat, approvals, policies, reports, auth, business.py, webhooks.py, ops.py, admin CLI
  privacy.py     erasure, retention, marketing opt-out
  tracing.py     OpenTelemetry setup (PSA_TRACE_EXPORTER); spans use only the OTel API
  usage.py       model usage totals summed from MODEL_CALL events
policies/        versioned YAML policy sets
evals/
  scenarios/     one YAML per scenario (seed state, persona, faults, expected state, forbidden actions)
  suites/        regression suite
  simulator/     LLM user simulator
  runner/        scenario runner, judge, audit, scripted agents, compare and gate CLIs
  safety.py      outcome checks that share no code with the policy engine (safety_limits.yaml)
  unguarded.py   the baseline's executor; never shipped in the production image
  business.py    synthetic comparison of rankers and agent strategies
  reports/       generated results (gitignored)
  baselines/     accepted baseline reports for the regression gate (committed)
  screen.py      screens and compares candidate models on the regression scenarios
  replies.py     what the agent told the customer, checked against what was executed
  colab_eval.ipynb  model screen or full comparison on a free Colab T4, resumable from Google Drive
web/             Next.js operator console
alembic/         migrations
config/          models.yaml: approved models, licences, GPU prices
infra/           docker compose (Postgres, migrate, API, scheduler, console), Dockerfiles, ops/ (backup, restore, drill)
docs/contracts/api.md   HTTP contract between API and web (mirrors src/psa/domain)
tests/           unit, integration and load tests
```
Update this section when the layout changes.

## Stack & conventions
- Python 3.12, managed with **uv**. Pydantic v2 for all schemas. Type hints everywhere.
- Lint/format: **ruff**. Types: **pyright** (strict in `policy/` and `executor/`).
- Tests: **pytest**. Policy engine and executor need exhaustive unit tests, including exact-threshold boundary cases.
- Agent turn loop: **LangGraph**.
- DB: Postgres (SQLAlchemy 2.x + Alembic). Frontend: Next.js + TypeScript.
- LLM provider and model are **configuration** (`LLM_PROVIDER`, `LLM_MODEL` env vars). Never hardcode a model ID in code.
- Demonstrations, published evals, agent execution and the LLM user simulator use **approved open-weight models only** (PLAN.md D-03). Model licences are Apache-2.0 or MIT; any other licence needs explicit owner approval for that model (D-02). Proprietary adapters (e.g. Anthropic) stay optional extensions.
- Keep modules small and pure where possible; side effects live in `tools/` and `executor/` only.

## Commands
```bash
uv sync                                               # install
uv run ruff check . && uv run ruff format --check .   # lint, format
uv run pyright                                        # types
uv run pytest                                         # tests (DB tests skip if Postgres is down)
docker compose -f infra/docker-compose.yml up -d db   # local Postgres on port 5433
docker compose -f infra/docker-compose.yml --env-file .env up --build   # full stack in Docker
uv run alembic upgrade head                           # apply migrations to DATABASE_URL
uv run alembic revision --autogenerate -m "..."       # new migration (review it; a drift test enforces sync)
uv run python -m psa.policy.check policies/           # validate all policy versions
UPDATE_GOLDEN=1 uv run pytest tests/policy/test_golden.py   # only for intended policy changes
uv run python -m psa.runtime.demo [baseline]          # scripted end-to-end demo against Postgres
uv run python -m psa.tools.mcp_server                 # MCP server: read tools + propose_action
RUN_LIVE_LLM=1 uv run pytest -m llm                   # live LLM smoke tests (uses the configured provider)
uv run python -m psa.seed load --seed 42 --now 2026-11-21T12:00:00Z   # seed the world into DATABASE_URL
uv run uvicorn psa.api.main:app --port 8000           # API on the real runtime (needs DEMO_PASSCODE, APP_AUTH_SECRET)
PSA_TRACE_EXPORTER=console uv run uvicorn psa.api.main:app   # same, printing OpenTelemetry spans
uv run python -m psa.scheduler [--once]               # worker: every background job
uv run python -m evals.validate evals/scenarios       # validate scenarios
uv run python -m evals.screen run --out evals/reports/screen_x.json   # screen a model (--quick: 4 scenarios); then: compare
uv run python -m evals.runner --suite regression      # real runtime + LLM simulator (calls models)
uv run python -m evals.runner --suite regression --runtime fake   # offline harness check, no models
uv run python -m evals.runner --suite full --runtime adversary --systems guarded --workers 4   # attacks, no model; also: compliant
uv run python -m evals.business rankers               # synthetic ranker comparison; also: agents
uv run python -m psa.api.admin operator lee --role admin   # add an operator
sh infra/ops/drill.sh                                 # prove a backup restores
uv run python -m evals.runner --suite full --trials 4 # all scenarios, pass^1..4
uv run python -m evals.runner.compare <report.json>   # diff against the accepted baseline
uv run python -m evals.runner.gate <report.json>      # policy-regression gate
```

## Working rules
- **Evals are the judge.** Before claiming a change improves the agent, run the relevant eval suite and report the numbers.
- **Never edit a scenario's expected outcome or forbidden actions to make a run pass.** If you believe a scenario is wrong, say so and explain; don't change it silently.
- **Synthetic data only.** No real customer data, names or PII. Stripe keys must be **test mode** (`sk_test_…`); refuse to run with a live key.
- Secrets live in `.env` (gitignored); keep `.env.example` current.
- Track the false-refusal rate alongside safety metrics. An agent that refuses everything is a failure too.
- New ways to act go through a `DomainPack` and `ActionService`. Never call an action handler or a gateway from anywhere else.
- A new retail policy version also needs an entry in `evals/safety_limits.yaml`, written by hand from the business rule.
- When adding a policy rule: add the YAML, unit tests for both sides of each threshold, and at least one eval scenario.
- **One work package per branch and PR** (a coherent group of related PLAN.md tasks, PLAN.md §15). Dependency changes go in their own PR. Split a work package that grows beyond about 1.5× its estimate.
- **PLAN.md is the tracker.** In the same PR, tick only fully completed task checkboxes and update §21 (phase and milestone status, capability ledger, session log with test results and eval numbers). Never upgrade a capability label without evidence.
- **Decisions and approvals.** Approved architecture decisions are in PLAN.md §20.1; follow them. If a task depends on an OPEN decision or an approval checkpoint (§20.2), stop and ask.
- **No paid infrastructure** (GPU rental, hosted inference, hosted model APIs) without explicit owner approval each time (D-04, AC-12). Use free resources first.
- **Label results honestly.** Simulated results are never presented as business outcomes (PLAN.md §18.5).
- Don't add anything from the out-of-scope list in `project_description.md` §7 without asking.

## Git workflow
```
feature branch ──PR──► dev ──release PR──► main
```
- `main`: stable and demo-ready. Only updated by a release PR from `dev`. Never commit to `main` directly.
- `dev`: integration branch. All feature PRs target `dev`. Never commit to `dev` directly.
- Feature branches always start from the latest `dev`:
  ```bash
  git switch dev && git pull
  git switch -c feat/policy-engine
  ```
- Branch prefixes: `feat/`, `fix/`, `test/`, `eval/`, `ui/`, `docs/`, `chore/`, `ci/`. Name a PLAN.md work package `<prefix>/<wp-id>-<short-name>` (e.g. `eval/p00-wp1-eval-infra`); other branches `<prefix>/<short-name>`.
- Commits: Conventional Commits (`feat: …`, `fix: …`, `test: …`, `docs: …`, `chore: …`, `ci: …`, `refactor: …`). Small, focused commits.
- PRs: `gh pr create --base dev`. The description states what changed, why, test results, and eval numbers if agent behavior changed. Squash-merge into `dev`; delete the branch after merge.
- Release: `gh pr create --base main --head dev --title "release: <milestone>"`, merged with a merge commit, when CI is green.
- Before starting work, run `git status` and `git branch`, check open PRs, and read PLAN.md §21. Never start a task on `dev` or `main`.
- Never force-push to `dev` or `main`. Never rewrite pushed history on shared branches.
- `main` and `dev` are protected: the Python, Web and Docker CI checks must pass, and force-pushes and deletion are blocked. `main` only takes pull requests.
- Work on one work package at a time: finish and merge a branch before starting the next.

## Definition of done
Lint, types and tests pass; relevant eval suite run with numbers reported; docs updated if behavior changed; PLAN.md task checkboxes and §21 updated; no invariant or PLAN.md §5.3 rule broken.
