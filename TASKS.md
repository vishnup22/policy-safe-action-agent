# Roadmap history

**Historical.** This file records what was built before [PLAN.md](PLAN.md) became the roadmap (2026-12-05) and is no longer updated. Every open item below is mapped to the PLAN.md task that now owns it; progress is tracked only in PLAN.md §21.

Design and acceptance metrics are in [project_description.md](project_description.md). Workflow is in [CONTRIBUTING.md](CONTRIBUTING.md).

Status: `[ ]` todo · `[~]` in progress · `[x]` done

## Built

### Core
- [x] Shared domain models for commerce, actions, decisions, events, reports and verification (`src/psa/domain/`)
- [x] Policy schema, loader and validator with a closed operator set; fact registry and resolver that read only from the system of record; pure, fail-closed engine (`src/psa/policy/`)
- [x] Policy set `larkspur-returns`: v1 (30-day window) and v2 (14-day window), boundary tests on both sides of every threshold, golden decision snapshot
- [x] Postgres store with an append-only event log (gap-free sequence numbers, trigger blocks updates and deletes), commerce repository, Alembic migrations
- [x] Deterministic synthetic world generator and fixture builders (`src/psa/seed/`)

### Agent runtime
- [x] Provider-agnostic LLM client: Ollama (native API with `num_ctx`), OpenAI-compatible servers and hosted free tiers, Anthropic, and a scripted client for tests
- [x] Read and write tools, Stripe test-mode gateway with a built-in simulator, live-key guard, MCP server
- [x] Executor: idempotency keys, timeouts, bounded retries for transient failures, no retry on card declines, per-tool circuit breaker
- [x] Guarded and baseline agents with the same tool surface; runtime factory and scripted demo
- [x] Approvals end to end: queue, resolve through the API, policy re-checked at execution, result relayed to the customer, safe across restarts
- [x] Durable follow-up scheduler with `FOR UPDATE SKIP LOCKED` claiming; fires exactly once across restarts and concurrent workers
- [x] Identity verification: email and order postal code against stored data, three-attempt lockout, available to both agents
- [x] OpenTelemetry spans for each turn, model call, tool call, policy decision and execution, with token, latency and cost totals per turn; console or OTLP export (Jaeger, Tempo, LangSmith)
- [x] Fault injection for every write tool and the payment gateway (`payments.refund`), wired into the runtime so scenarios can target either, with idempotency tests

### API and console
- [x] FastAPI app implementing every route in `docs/contracts/api.md`, including rule-level policy diffs; HMAC-signed demo tokens
- [x] Operator console: chat with decision cards, replay timeline, approvals queue, policy list and diff view, eval dashboard, landing page; live and mock modes
- [x] Model usage in the console: calls, latency, tokens and cost per conversation and in total, from the API
- [x] Console shows verification, approval results and follow-ups; Vitest coverage and Playwright smoke tests at 375 and 1440 px
- [x] Landing page Lighthouse performance: mobile 86–94 (four local runs, simulated mobile throttling), desktop 99–100. Phones get a still aurora, and the mono font loads only where it is used
- [x] Dockerfiles for the API and console; one `docker compose up` runs migrations, seeds an empty database and starts the API, worker and console. CI builds both images; the console image is a standalone Next server (about 390 MB)
- [x] Live-mode Playwright suite passes against the Docker stack, including the policy diff view

### Evaluation
- [x] Scenario schema, JSON Schema export and validator; 157 scenarios across 11 categories; 25-scenario regression suite
- [x] Eval runner: isolated schema per trial, LLM user simulator, independent audit, final-state judge, pass^k, resumable parallel runs, cost budget
- [x] Infrastructure errors counted separately and retried on resume
- [x] Report comparison and policy-regression gate CLIs
- [x] Opt-in load test: concurrent conversations, event-sequence integrity, approval race (one 200, one 409), p95 latency
- [x] Colab notebook that runs the regression suite on a free T4 (`evals/colab_eval.ipynb`); reports record the agent and simulator models

### Operations
- [x] Branch protection on `main` and `dev`: Python, Web and Docker checks required; no force-pushes or deletion; `main` takes pull requests only
- [x] Deployment guide (`docs/deployment.md`)

## Open at handover (now tracked in PLAN.md)

### Evaluation results
- [ ] First real-model run of the regression suite for baseline and guarded agents; publish the report in the console and landing page → P00-T04, P00-T17
- [ ] Commit the accepted baseline (`evals/baselines/regression.json`) from that run → P00-T05
- [ ] CI job that runs the regression gate on recorded transcripts with a scripted model, so no live model is needed in CI → P00-T11
- [ ] Policy-change demo: switch the default to v2 (14-day window) and show the gate output and behavior diff → P00-T18
- [ ] Full run with k = 4 on all scenarios → P00-T16

### Agent quality
- [ ] Tune prompts from eval failures (no scenario edits), with before and after regression numbers. Known issue: the model sometimes fills in verification details itself instead of asking the customer → P00-T07

### Operations
- [ ] Public demo of the console in mock mode (Vercel) → P09-T04
- [ ] Hosted live deployment with authentication: managed Postgres, the API image and a hosted model (steps in `docs/deployment.md`) → P08-T16, P09-T01, D-21

### Documentation
- [ ] Failure analysis (`docs/failure-analysis.md`): what still fails and why → P00-T06
- [ ] Results table in the README once the first real run is in → P00-T17

## Later (at handover)
- [ ] A second domain (airline rebooking) on the same engine → P2 (appointments test domain, D-07); a second production domain is deferred, PLAN.md §17.6
- [ ] LangSmith Tool Gateway integration → deferred, PLAN.md §17.6
