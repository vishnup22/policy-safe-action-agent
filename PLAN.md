# PLAN.md: Autonomous Business Optimization Platform

**Master roadmap and single source of truth for product development.**

| | |
|---|---|
| Created | 2026-12-03 |
| Baseline commit | `dev` at `dd84004` |
| Inputs | Repository code and docs; repository analysis of 2026-12-03 (findings W1–W10, reproduced in §4); `MARKET_RESEARCH.md` (2026-12-03) |
| Revision | r4, 2026-12-21: roadmap A–I approved and built (§15.0); it replaces the order and milestones of P0–P9, whose text stays as design background. Earlier: r3, 2026-12-05 (code-complete product, §15.1); r2, 2026-12-03. See §21.6 |
| Status | Accepted. Remaining OPEN decisions in §20 are decided as their dependent work packages approach |
| Working name | "Policy-Safe Action Agent" (`psa`), kept for now (D-01) |

**How to use this document**

- Every implementation session reads §21 (Progress tracking) first, works on one **work package** (a coherent group of related task IDs delivered as one PR, §15), and updates §21 and the task checkboxes before finishing.
- A checkbox records **implementation** completion: the task meets the code-complete definition (§15.1) and its tests pass. Where agent behaviour changed, eval numbers are recorded in §21; if no GPU is available, the run is a pending item in the external validation ledger (§21.5). *Validation tasks* (§15.1) are ticked only when the external work is actually done.
- Decisions with status OPEN in §20 must be approved by the project owner before the dependent tasks start.
- Work is organised toward four milestones: **MS-A** early commercial pilot, **MS-B** complete product demonstration, **MS-C** production learning, and **MS-P**, the code-complete commercial product that is the final deliverable (§15.1, §16, §17.7). Each work package states which milestone needs it; work packages marked Optional, Conditional or Deferred are not required by any milestone.
- Missing credentials, accounts, infrastructure, GPUs, real data or a pilot never block implementation work. They are tracked in the external validation ledger (§21.5).
- PLAN.md is the single source of truth for the roadmap, task status and progress. `CLAUDE.md` and `AGENTS.md` point here and do not keep their own task lists; `TASKS.md` is kept as historical documentation of what was built before this plan (D-17). `MARKET_RESEARCH.md` is the market and competitor research this plan draws on.
- This plan does not override `CLAUDE.md` or `AGENTS.md`. The six architecture invariants hold in every phase. Where a phase needs one of them reinterpreted (for example, the baseline agent and the new executor grant, D-05), the plan says so and asks first.

**Evidence labels used throughout**

| Label | Meaning |
|---|---|
| **[V]** | Verified in this repository's code or docs at `dd84004` |
| **[MR §n]** | From `MARKET_RESEARCH.md`, section n. Inherits that document's source-quality tags. |
| **[Hub]** | Hugging Face Hub metadata read on 2026-12-03 (license tags only; legal review still required) |
| **[A]** | Assumption or inference. Needs validation. |
| **[R]** | Recommendation in this plan |

**Capability status labels** (used in §4 and §21; never upgrade a label without evidence)

| Label | Meaning |
|---|---|
| Designed | Specified in this plan or an ADR; no code |
| Implemented | Code merged to `dev` |
| Tested | Unit/integration tests pass in CI |
| Live-validated | Exercised against the real third-party service or infrastructure (test account, development store, provisioned IdP or KMS), with synthetic data |
| Simulated | Measured only against simulated customers or simulated business outcomes |
| Pilot-validated | Measured with a real merchant in a controlled pilot, against an agreed baseline |
| Production-validated | Measured in sustained paid production use |

Simulated financial results are never reported as business outcomes. Any revenue, margin or savings figure in a document, demo or sales conversation carries its label.

---

## Table of contents

1. [Executive summary](#1-executive-summary)
2. [Product vision and target customers](#2-product-vision-and-target-customers)
3. [Competitive findings and differentiation hypotheses](#3-competitive-findings-and-differentiation-hypotheses)
4. [Current repository assessment](#4-current-repository-assessment)
5. [Target architecture](#5-target-architecture)
6. [Core and domain boundaries](#6-core-and-domain-boundaries)
7. [Proposed repository structure](#7-proposed-repository-structure)
8. [Agent hierarchy and responsibility matrix](#8-agent-hierarchy-and-responsibility-matrix)
9. [Agent communication, permissions and state](#9-agent-communication-permissions-and-state)
10. [Model selection and serving strategy](#10-model-selection-and-serving-strategy)
11. [RL architecture and training strategy](#11-rl-architecture-and-training-strategy)
12. [Data and integration architecture](#12-data-and-integration-architecture)
13. [Security and execution architecture](#13-security-and-execution-architecture)
14. [Evaluation and testing strategy](#14-evaluation-and-testing-strategy)
15. [Detailed phased implementation roadmap](#15-detailed-phased-implementation-roadmap)
16. [Phase dependency graph and critical paths](#16-phase-dependency-graph-and-critical-paths)
17. [Milestone scopes, optional enhancements and deferred features](#17-milestone-scopes-optional-enhancements-and-deferred-features)
18. [Commercial validation and release criteria](#18-commercial-validation-and-release-criteria)
19. [Risk register](#19-risk-register)
20. [Architecture decisions requiring approval](#20-architecture-decisions-requiring-approval)
21. [Progress tracking](#21-progress-tracking)

Appendices: [A. Engineering principles](#appendix-a-engineering-principles) · [B. Assumptions](#appendix-b-assumptions) · [C. Third-party component licence review](#appendix-c-third-party-component-licence-review) · [D. Glossary](#appendix-d-glossary)

---

## 1. Executive summary

**What we are building.** A platform where AI agents running on commercially licensed open-weight models take real business actions (refunds, cancellations, exchanges, offers, recommendations) and choose between them to improve revenue, margin and cost. A deterministic, versioned policy engine decides what is allowed, and an idempotent executor carries out only authorised actions. A minimal orchestrator → supervisor → worker hierarchy coordinates the agents. E-commerce on Shopify is the first production domain. A minimal appointments domain, used only in tests, proves that the core is domain-independent. A second industry then becomes a new domain pack (actions, facts, tools, policies, schemas, integrations, rewards), not a rewrite.

**What we start from [V].** A well-tested single-domain, single-tenant demo with the hard parts of the safety core already done: a pure fail-closed policy engine with 19 typed facts and 22 rules per policy version, an idempotent executor, approvals with re-check, an append-only event log, a 157-scenario adversarial eval harness with an independent audit, provider-agnostic model adapters, and an operator console. It has **no real-model results yet**, one agent per conversation, no tenancy, no real commerce integration and ten known technical weaknesses (W1–W10, §4.4).

**What the market tells us [MR §1, §6].** Support agents that take order actions are commoditised (Gorgias, Intercom Fin, Zendesk, Sierra, Decagon, Hay.chat and others, at about $0.90–$2.00 per resolution). Generic pre-execution policy gates exist as open source (Microsoft AGT, ActionProxy). Hierarchical orchestration is a framework feature. "Deterministic eligibility, then learned ranking" is the established enterprise pattern (Pega, Braze). What is less documented publicly: turning system-of-record facts into fail-closed policy inputs, publishing comparable policy-compliance evidence, and running self-hosted with open-weight models. None of these is a proven advantage until customers confirm it.

**How this plan responds** (revision r2 applies the owner's decisions of 2026-12-03).

1. **Evidence first (Phase 0).** Real baseline vs guarded numbers on open-weight models, including ≈4B candidates, on free GPUs. A committed regression baseline, honest open-weight cost accounting, decision-level replay and a τ²-bench retail feasibility run.
2. **An enforceable safety core (Phase 1).**
   - The executor refuses to act without a single-use grant, consumed in the same transaction as the idempotency claim.
   - Per-resource locks prevent races between concurrent actions.
   - Model inference moves out of database transactions, and payments get an outbox with reconciliation.
   - Unguarded evaluation execution is isolated from production.
   - Authentication uses standard OIDC with Keycloak as the initial identity provider (D-32), PII is separated, encrypted and erasable by crypto-shredding (D-10), and tenants share PostgreSQL under row-level security (D-06).
3. **Domain independence from the start (Phase 2).** An e-commerce domain pack plus an appointments test domain, without speculative framework.
4. **A genuine but minimal hierarchy (Phase 3).** Orchestrator → one Customer Operations supervisor → workers. Direct and single-agent paths stay in use for request classes where they perform better. More supervisors and workers are added only on evidence.
5. **Three measurable business workflows (Phase 5).**
   - Sales recommendation.
   - Customer retention: offers only with explicit consent, and the original request always stays available.
   - Operational cost optimisation: choosing the return method.

   All three use deterministic calculators and policy. Their results are labelled Simulated, and no real revenue claims are made.
6. **A policy-constrained contextual bandit in a synthetic business environment (Phases 6–7).** It logs behaviour-policy probabilities correctly, handles delayed rewards and accounts through one merchant ledger. Online learning happens only with authorised real-world data and approval checkpoint AC-07.
7. **Commercial validation in parallel from week one:** customer discovery, a "policy leakage" audit offer, employment-oriented public artefacts and upstream contributions.
8. **A code-complete commercial product (MS-P), not an MVP or a simulated prototype.** Every mandatory work package ships production integration adapters, authentication flows, configuration contracts, migrations, security controls, error handling, deployment configuration and automated tests that run without live credentials. Implementation status and external validation are tracked separately (§15.1, §21.5).

**Milestones** (§16, §17). The final deliverable is **MS-P** (§17.7):

| Milestone | What it proves | Built from |
|---|---|---|
| **MS-A Early commercial pilot** | Policy-governed execution on a real integration with one merchant | P0, P1, P2, P03-WP1, P4, P8-lite, P09 pilot tasks |
| **MS-B Complete product demonstration** | Hierarchical agents, sales, retention and cost workflows, policy-constrained bandit in simulation | P0–P2, P3, P5, P6, P7 (simulation), P04-WP5 (gate mode), P09-T11 |
| **MS-C Production learning** | Controlled optimisation with authorised real-world outcomes | Code in MS-P; activation needs MS-A pilot data + MS-B + AC-07 |
| **MS-P Code-complete commercial product** (final deliverable) | Every mandatory work package implemented, tested and deployable; only external items (credentials, accounts, infrastructure, live validation, GPU runs, real data, pilot) remain pending | Implementation parts of all mandatory work packages, P0–P9 (§17.7) |

**Critical path to the early pilot:** P0 → P1 → P2 → P4 → P8-lite → MS-A. MS-B shares P0–P2, then runs P3 → P5 → P6 → P7 (simulation). **Sequencing (D-31, decided):** MS-B first, unless a design partner signs a letter of intent by the end of P2.

**Where things stand (r4):** roadmap A–I is implemented and tested with scripted agents, synthetic data and simulated integrations. No model has been evaluated and no live shop has been connected. Next: the external validation in §15.0.

---

## 2. Product vision and target customers

### 2.1 Vision

> Businesses can let AI agents act on their behalf because every action is provably within policy, every decision is explainable from authoritative facts, and the system measurably improves outcomes within those limits.

Three operating modes share one core:

| Mode | What the customer gets | Built on |
|---|---|---|
| **Standalone** | Our agents handle customer operations (returns, refunds, cancellations, exchanges, retention, pre-sales) in the merchant's channel | Phases 3–5 |
| **Gate** | A Decision API and MCP server that sit behind the merchant's *existing* AI agent or app: propose → decide → grant → execute, with audit | Phases 1, 4 |
| **Audit** | A "policy leakage" report: our adversarial scenario suite run against the merchant's policy and (where possible) their current agent | Existing eval harness, Phase 0 |

### 2.2 Positioning

- **Not another support chatbot.** The product is *policy-governed autonomous operations*: actions that move money or commitments, chosen to improve measurable outcomes (refund deflection to exchanges or store credit, retention saves, attach rate, handle-time savings), with proof of compliance.
- **Differentiation hypotheses, not claims** (§3.3): system-of-record fact resolution with fail-closed decisions; independent, reproducible compliance evidence; self-hosted open-weight operation; learning constrained by deterministic policy.
- **The complete product demonstration (MS-B) shows three measurable workflows:** sales recommendation, customer retention with consented offers, and operational cost optimisation (return method). Hierarchical agents run them, and a policy-constrained bandit optimises retention in a synthetic environment. All outcome figures are labelled Simulated until pilot data exists.

### 2.3 Target customers

| Segment | Why | Status |
|---|---|---|
| **Primary: small and mid-sized Shopify merchants** with meaningful return/refund volume, and the **agencies** that run their CX | Large enterprises are dominated by Sierra, Decagon, Agentforce [MR §8]. Shopify + one helpdesk is the minimum integration surface [MR §5.9]. | [A] Hypothesis; validate in PC track |
| **Secondary: teams already running an AI support agent** (Gorgias, Intercom, in-house) that need a governance gate or compliance evidence | Gate and Audit modes; low switching cost | [A] Hypothesis |
| **Tertiary: data-sensitive merchants** wanting self-hosted, open-weight operation | Hay.chat self-hosts but generates with OpenAI; Chatwoot Captain uses a customer-supplied key [MR §1.7] | [A] Hypothesis |
| **Later: second vertical** (e.g. subscriptions, travel rebooking, field-service scheduling) | Domain-pack architecture | Deferred until a paying first domain |

**Buyer personas [A]:** e-commerce founder/GM (cost, revenue), Head of CX/Operations (handle time, consistency, risk), agency owner (margin per client, differentiation), finance/risk (refund leakage, auditability).

**Jobs to be done [A]:** "resolve routine order issues without staff, without giving away money the policy doesn't allow"; "turn refunds into exchanges or credit where the customer is happy to"; "prove to my finance team / auditor that the bot followed our policy"; "let our existing bot take actions safely".

---

## 3. Competitive findings and differentiation hypotheses

### 3.1 What we take from MARKET_RESEARCH.md

| Finding | Source | What this plan does with it |
|---|---|---|
| Support agents with order actions are commoditised; ~$1 per resolution is the price anchor | [MR §1.1, §4.3] | Don't lead with "AI support agent". Lead with policy-governed operations, compliance evidence and outcome optimisation. Keep inference cost far below the anchor (target in §10.6). |
| Generic pre-execution gates are open source (AGT, ActionProxy); OPA/Cedar/Cerbos decide but don't fetch facts | [MR §1.2, §3.13–3.15] | Keep our engine; invest in **fact resolution from systems of record**. Borrow ActionProxy's one-time execution grant (P01-T01). Treat AGT/OPA/Cedar as optional interop targets, not replacements (D-14). |
| Hierarchy is a framework feature; no public evidence it improves CX outcomes | [MR §1.3, §5.1] | Build a **minimal genuine** orchestrator → supervisor → worker hierarchy on the LangGraph we already use, and keep direct and single-agent paths for request classes where they perform better (path table, P03-T20). |
| Eligibility-then-ranking is the established pattern (Pega, Braze) | [MR §1.4, §3.5–3.6] | Policy mask → contextual bandit ranking. We follow the pattern; we don't claim to have invented it. |
| τ²-bench has a retail domain with dual control | [MR §1.5] | Run it unmodified for comparable numbers (P00-T12). Any "gated" variant is reported separately as non-comparable. |
| TGI is in maintenance mode; vLLM/SGLang recommended; small open models score modestly on τ-bench | [MR §1.6, §3.19] | vLLM for production serving, Ollama for development. Evaluate several licence-cleared models on our own suite before choosing. |
| Returns abuse is a large reported cost | [MR §1.7] (vendor claim) | Abuse signals as deterministic facts feeding policy (P05-T11), not a separate fraud product. |
| Recommended: evidence first, harden, one real integration, leakage report, interop, instrument, conditional bandit, defer hierarchy | [MR §7] | Adopted, **except** we keep domain boundaries, a lightweight hierarchy, open-weight-only models and simulation-first RL from the start, as decided by the project owner. Each is kept deliberately small and gated by evidence. |

### 3.2 Where we deliberately depart from the market research

| MR recommendation | Our decision | Why, and how risk is contained |
|---|---|---|
| Defer hierarchy until demand is shown [MR §7 #8] | Required minimal orchestrator → supervisor → worker hierarchy in P3 (D-30) | Owner decision. Contained by: one supervisor, four workers, bounded delegation, §8.4 expansion rules, and a path table that keeps simpler paths where they win. The hierarchy is on the MS-B path, not the MS-A path. |
| Defer domain independence until a second paying domain [MR §6] | Establish boundaries in P2, with an appointments test domain (D-07) | Owner decision. Contained by: boundaries only (registries and protocols), test-only second domain, no plug-in loader, no marketplace. |
| Bandits only after design-partner data [MR §6 entry point 4] | Working policy-constrained bandit and synthetic environment required for MS-B | Owner decision. Contained by: simulation results labelled Simulated, no outcome imputation from shadow mode, online learning only with authorised data and AC-07 (MS-C). |
| Anthropic adapter exists [V] | Proprietary adapters are optional extensions only (D-03, decided) | All demonstrations, agent execution and LLM-based simulations use approved open-weight models, enforced by a profile guard (P00-T20). |

### 3.3 Differentiation hypotheses (each must be validated or dropped)

| ID | Hypothesis | Validation method | Kill / pivot signal |
|---|---|---|---|
| H1 | Merchants and agencies will pay for **independent evidence** that an AI agent follows their refund/return policy | 10+ discovery interviews; offer a paid or free-for-feedback "policy leakage" audit (PC-T04) | Fewer than 2 of 10 express willingness to pay or to trial |
| H2 | **Fact-resolved, fail-closed decisions** reduce unauthorized actions vs prompt-only policy *without* raising false refusals beyond 5 points | P0 real-model evals; P4 integration suite | Guarded false-refusal > baseline + 5 pts after prompt tuning, or no unauthorized-action gap on the baseline |
| H3 | **Self-hosted open-weight** operation matters to a reachable segment | Discovery interviews; pilot requirements | No interviewee ranks data residency / model control in their top 3 concerns |
| H4 | **Policy-constrained optimisation** (e.g. refund → exchange/credit) creates measurable value merchants recognise | Simulation (labelled), then pilot A/B or before/after vs agreed baseline | Pilot shows no significant lift, or merchants reject offer flows as customer-hostile |
| H5 | **Gate mode** (our Decision API/MCP behind someone else's agent) is easier to sell than a full agent | Discovery; one integration partner conversation | No partner or merchant agrees to trial the gate |

---

## 4. Current repository assessment

### 4.1 Summary [V]

The repository is a well-engineered, single-domain, single-tenant demo. The safety core is solid and reusable. No agent claim has been measured with a real model yet. It is not yet a product, and not yet a multi-agent or RL system.

### 4.2 Component inventory and status

| Component | Location | Status label | Notes |
|---|---|---|---|
| Policy engine, loader, 19 facts, 22 rules × 2 versions | `src/psa/policy/`, `policies/larkspur-returns/` | Tested | Pure; fails closed on missing facts and when no rule applies; facts snapshot per decision; golden snapshot |
| Guarded and baseline agents | `src/psa/agent/` | Tested (scripted LLM only) | Same per-action tool names; LangGraph model⇄tools loop, max 12 steps |
| LLM adapters | `src/psa/llm/` | Tested (mocked HTTP); manual real turns only | Ollama native, OpenAI-compatible (HF router, vLLM, LM Studio, Groq, OpenRouter), Anthropic, scripted |
| Executor | `src/psa/executor/executor.py` | Tested | Idempotency-key claim, savepoint per attempt, bounded retries, in-memory circuit breaker |
| Approvals | `src/psa/executor/approvals.py`, `runtime/agent_runtime.py:212-238` | Tested | Policy re-checked at execution |
| Identity verification | `src/psa/verification/` | Tested | Email + order postal code; 3-attempt lockout per conversation |
| Scheduler (follow-ups) | `src/psa/scheduler/` | Tested | `FOR UPDATE SKIP LOCKED`, simulated clock |
| Event log | `src/psa/store/event_log.py`, migration 0001 | Tested | Append-only via DB trigger; gap-free seq per conversation |
| Replay engine | — | **Not implemented** | Docs claim replay determinism; only event reading exists |
| Stripe test gateway + simulator | `src/psa/tools/payments.py` | Tested with simulator | Live keys refused |
| MCP server | `src/psa/tools/mcp_server.py` | Tested | Read tools + `propose_action`; unauthenticated, env-configured session |
| API | `src/psa/api/` | Tested (contract tests) | One shared passcode, one principal |
| Console | `web/` | Tested (Vitest, Playwright) | Chat, replay timeline, approvals, policy diff, evals, usage |
| Tracing/usage | `src/psa/tracing.py`, `src/psa/usage.py` | Tested | Cost is $0 for any unpriced (open-weight) model |
| Eval harness | `evals/` | Tested (fake runtime) | 157 scenarios, 11 categories, 25-scenario regression suite, audit, judge, pass^k, gate. **No committed report or baseline.** |
| Load test | `tests/load/` | Tested (opt-in) | |
| Tenancy, RBAC, real integrations, customer channel | — | Not implemented | |

### 4.3 Strengths to preserve [V]

- The LLM proposes; deterministic code decides, behind a clean port (`runtime/ports.py`). The API and eval runner depend only on protocols.
- Decisions are fail-closed and explainable (rule IDs, reason codes, facts snapshot, policy version).
- Idempotency works across retries and restarts; Stripe receives the key too.
- The eval methodology judges final state, audits every executed action independently, separates infrastructure errors and supports resumable, budgeted runs.
- Model choice is configuration.

### 4.4 Technical weaknesses W1–W10 [V]

| # | Issue | Where | Impact | Addressed in |
|---|---|---|---|---|
| W1 | Model inference runs inside the DB transaction that holds the conversation row lock | `runtime/agent_runtime.py:100-134` | Long turns hold connections and locks; throughput collapses under concurrency | P01-T03 |
| W2 | Stripe call happens inside a DB savepoint | `tools/write_tools.py:50-60` | If the commit fails, money moved with no local record | P01-T04, P01-T05 |
| W3 | Executor does not require a `Decision`; enforcement relies on the agent's call path | `executor/executor.py:92-139` | Invariant 1 is held by convention, not by code | P01-T01, P01-T02 |
| W4 | Verification lockout counts failures per conversation only; email + postcode is weak proof | `verification/__init__.py` | Unlimited guessing across conversations | P01-T07, P04-T11 |
| W5 | One shared passcode, one principal `demo-operator`, approver hardcoded, no login rate limit | `api/auth.py`, `api/app.py` | No accountability for approvals | P01-T09, P01-T10 |
| W6 | Starting a conversation by email links the customer without verification; read tools then return their orders | `api/app.py:142-159`, `tools/read_tools.py` | Acceptable for an operator demo; a data leak if exposed to customers | P01-T11 |
| W7 | Circuit-breaker state lives in process memory | `executor/executor.py:53-78` | Not shared across API replicas | P01-T06 |
| W8 | Actions are a closed enum, facts hardcoded, tools in static registries | `domain/actions.py`, `policy/facts.py`, `tools/*` | A new domain touches 5+ modules | P02 |
| W9 | Personal data in an event log whose trigger blocks deletes | migration 0001 | Conflicts with GDPR/CCPA erasure | P01-T12 |
| W10 | Model invents verification details instead of asking the customer | `TASKS.md` | Safety layer catches it; customers see false refusals | P00-T07 |

### 4.5 Documentation and code mismatches [V]

| # | Mismatch | Fix |
|---|---|---|
| DM1 | `agents.py` docstring says the guarded agent uses a single `propose_action` tool; it exposes per-action tools (`propose_action` exists only in the MCP server) | P00-T14 |
| DM2 | Invariant 6 and `project_description.md` §3, §6, §8 describe replay determinism that isn't built | P00-T10 (build decision-level replay) |
| DM3 | `langsmith`, `tenacity`, `langchain-core` declared but not imported directly; LangSmith only via OTLP | P00-T15 |
| DM4 | `cost_usd` is 0 for every unpriced (open-weight) model | P00-T03 |
| DM5 | `--workers` doesn't parallelise model calls: `Budget.lock` wraps the simulator call and the whole runtime turn (`evals/runner/core.py`) | P00-T02 |
| DM6 | `llm/types.py` calls transcripts append-only, but the transcript row is overwritten each turn | P00-T14, P03-T06 |
| DM7 | `project_description.md` §7 lists multi-tenant hosting, billing, SSO and fine-tuning as out of scope; this plan needs tenancy and SSO (fine-tuning stays out) | **Resolved 2026-12-05** (AC-00) |
| DM8 | `CLAUDE.md`/`AGENTS.md` name `TASKS.md` as the roadmap | **Resolved 2026-12-05** (AC-00, P00-T19, D-17) |

Labels DM1–DM8 (documentation mismatches) are distinct from the intermediate milestones M1–M9 in §21.4.

### 4.6 Readiness for multi-agent and RL [V/A]

- **Multi-agent:** `run_turn` already takes the system prompt, tools and dispatch function as parameters, so workers are cheap to define. Missing: agent identity on events, per-agent transcripts, scoped tool registries, typed delegation.
- **RL:** `evaluate()` is pure and cheap enough to serve as an action mask; `ActionIntent` is a clean action schema; the seed world, simulated clock and fault injection are a start on an environment. Missing: business rewards, logged candidates and propensities, outcome events, and a simulator fast enough for learning (current LLM-driven trials take tens of seconds to minutes per turn).

---

## 5. Target architecture

### 5.1 Logical architecture

```mermaid
flowchart LR
    subgraph Entry["Entry points"]
        CH["Customer channel<br/>Chatwoot agent bot / web widget"]
        EXT["External AI agents<br/>Decision API + MCP"]
        OPS["Operator console<br/>approvals, policies, analytics"]
    end

    subgraph Agents["Agents (open-weight LLMs, propose only)"]
        OR["Orchestrator<br/>rules + small-model classifier"]
        SUP["Customer Operations supervisor<br/>bounded plans"]
        SW["Service worker"]
        STW["Status worker"]
        SAW["Sales worker (P5)"]
        RW["Retention worker (P5)"]
    end

    subgraph Core["Deterministic core (domain-agnostic)"]
        FR["Fact resolver"]
        PE["Policy engine<br/>versioned YAML, closed operators"]
        GR["Grant issuer"]
        CALC["Calculators<br/>margin, offer value, return cost"]
        REC["Recommendation service"]
    end

    subgraph Learning["Optimisation (outside authorisation)"]
        CG["Candidate generator"]
        SEL["Selector<br/>baseline or contextual bandit"]
    end

    subgraph Exec["Execution"]
        EX["Executor<br/>atomic grant consumption + idempotency"]
        OB["External-operation outbox<br/>+ reconciliation"]
    end

    subgraph SoR["Systems of record"]
        SH["Shopify (P4)"]
        PAY["Payments"]
        LDB["Platform DB<br/>mirror, conversations, consents"]
    end

    LOG[("Append-only event log<br/>+ decision-point log + ledger")]
    ENV["Synthetic business environment (P6)<br/>no LLM per step"]

    CH --> OR
    CH -->|structured consent| LDB
    EXT --> PE
    OR -->|supervised path| SUP
    OR -->|direct path| SW & STW
    SUP --> SW & STW & SAW & RW
    SW & SAW & RW -->|ActionIntent| PE
    SAW --> REC
    SUP --> CG --> PE
    PE -->|available set| SEL -->|ranked options| SUP
    FR --> PE
    SoR --> FR
    CALC --> FR
    PE --> GR --> EX
    OPS -->|approval| GR
    EX --> OB --> SH & PAY
    SH -->|webhooks| LDB
    Agents & Core & Exec & Learning --> LOG
    LOG --> ENV
    ENV --> SEL
```

### 5.2 Request path with grants (target after P1)

```mermaid
sequenceDiagram
    participant C as Customer / external agent
    participant A as Orchestrator + agents
    participant P as Policy engine
    participant G as Grant issuer
    participant X as Executor
    participant S as System of record
    participant L as Event log

    C->>A: message
    Note over A: no DB transaction held during inference (W1)
    A->>P: ActionIntent (structured args only)
    P->>S: resolve facts
    P-->>L: POLICY_DECISION (facts snapshot, rule IDs, version)
    alt ALLOW
        P->>G: decision
        G-->>L: GRANT_ISSUED (intent hash, expiry, single use)
        G->>X: grant + intent
    else REQUIRE_APPROVAL
        P-->>C: pending approval
        Note over G: operator approves, re-decide, then grant
    else DENY or REQUIRE_VERIFICATION
        P-->>A: reason codes, customer-safe message
    end
    Note over X: Txn A: resource lock, re-decide, consume grant, claim key, record PENDING
    X->>S: external call with idempotency key (no transaction open)
    Note over X: Txn B: record result, ACTION_EXECUTED or ACTION_FAILED
    X-->>L: events
    Note over X,S: reconciler resolves stale PENDING and UNKNOWN operations
```

### 5.3 Architectural rules (additions to the six invariants)

| # | Rule | Enforced by |
|---|---|---|
| R1 | The executor runs nothing without a valid, unconsumed execution grant bound to the exact intent | P01-T01 + tests |
| R2 | Learning components output rankings over the available set only; they never produce decisions, grants or policy | P07-T03, P07-T13 |
| R3 | No database transaction is open while a model call is in flight | P01-T03 |
| R4 | External side effects are recorded as PENDING before the call and reconciled after | P01-T04 |
| R5 | Core modules import no domain module | P02-T13 |
| R6 | Facts, decision snapshots, decision-point features and ledger entries contain no direct personal data | P01-T12, P01-T22 |
| R7 | Business calculations (money, margin, eligibility, return cost, rewards) are deterministic code, never LLM output | Code review + P05/P07 tests |
| R8 | Model IDs and revisions live in configuration, pinned by revision hash | P03-T01 |
| R9 | Grant consumption, idempotency claim and PENDING outbox row commit in one transaction under a per-resource lock | P01-T19, P01-T20 |
| R10 | Unguarded (baseline) execution exists only in the `evals` package and runs only in the eval profile against an eval schema with simulated payments | P01-T21 |
| R11 | An offer executes only with a structured consent record matching its exact terms; the customer's original request always stays available | P04-T18, P05-T15 |
| R12 | Exploration samples only from the available set (policy mask ∩ customer-rights filter ∩ caps) | P07-T03, P07-T13 |
| R13 | Demonstrations, agent execution and LLM-based simulations use only approved open-weight models | P00-T20 |
| R14 | Every tenant table carries `tenant_id` with row-level security enabled; the application role cannot bypass RLS (D-06) | P02-T14, P08-T02 |
| R15 | Live payment credentials and real customer data are refused by default in every profile; enabling either for a tenant needs a recorded approval (AC-13, AC-05) | P08-T19, P08-T20 |

---

## 6. Core and domain boundaries

### 6.1 What is core, what is domain

| Core (domain-agnostic, `psa.core` + existing generic modules) | Domain pack (e.g. `psa.domains.ecommerce`) |
|---|---|
| Policy schema, loader, closed operator set, engine, precedence | Fact specs (name, type, resolver, applicable actions, allowed values) |
| `ActionIntent` envelope, idempotency, grants | Action specs: name, args model, side-effect class (money / commitment / info), write handler |
| Executor, outbox, reconciliation framework, circuit breaker | Write handlers and external adapters (Shopify, Stripe) |
| Event log, decision-point log, replay | Reason codes (registered closed set per domain) |
| Approvals, verification framework, scheduler | Read tools; verification methods |
| Agent runtime, orchestrator, supervisor and delegation contracts, path selection | Agent specs, prompts and supervisor task sets for that domain |
| Eval harness (runner, judge, audit, metrics, gate) | Scenario entity types, overrides, assertions, seed world |
| Learning framework (slots, available set, selectors, OPE), merchant ledger, synthetic environment kernel | Decision slots, candidate generators, featurizers, reward functions, environment population model |
| Tenancy, auth, RBAC, metering | Policy sets and templates |

### 6.2 Domain registration contract (P02-T02) [R]

A domain registers itself once at start-up; nothing is discovered dynamically (no plug-in loader, D-08).

```python
# Sketch only. Final shape decided in the P2 ADR.
class DomainPack(Protocol):
    name: str  # "ecommerce"
    version: str
    actions: Mapping[str, ActionSpec]  # args model, side-effect class, handler key
    facts: Mapping[str, FactSpec]  # generalised from policy/facts.py FactSpec
    reason_codes: frozenset[str]  # closed set, validated at policy load
    read_tools: Mapping[str, ReadToolSpec]
    write_handlers: Mapping[str, WriteHandler]
    fact_source: Callable[[SourceContext], FactSource]
    verification_methods: Mapping[str, VerificationMethod]
    scenario_entities: Mapping[str, type[BaseModel]]  # for eval overrides/assertions
    # Added in P6/P7, optional until then:
    outcome_types: Mapping[str, type[BaseModel]]
    decision_slots: Mapping[str, DecisionSlotSpec]
    reward_functions: Mapping[str, RewardFn]
```

Typing stays strict: `ActionIntent.args` is validated through the registry into the domain's typed Pydantic model at the boundary, so `policy/`, `executor/` and `domain/` remain pyright-strict.

### 6.3 Boundary rules

- Policy YAML gains an optional `domain:` header; files without it default to `ecommerce`. **Existing versioned policy files are not edited** (D-09).
- Existing events must still parse after the change; e-commerce golden decisions must be byte-identical.
- E-commerce is the first production domain. The minimal second domain is **appointments** (D-07, decided). It lives under `tests/` only and exists to prove the boundary: book, cancel and reschedule with notice-window policies, no payments. It is not a product.

---

## 7. Proposed repository structure

Incremental: modules move one PR at a time behind re-export shims, and the shims are removed only after all imports are updated. The package name `psa` stays until D-01 is decided.

```
src/psa/
  core/                    # P2  domain-agnostic contracts: ActionSpec, FactSpec, DomainPack, registry
  domain/                  # existing shared contracts (envelope types stay here; e-commerce types move)
  domains/
    ecommerce/             # P2  actions, facts, reason codes, read tools, write handlers, seed, agent specs
      offers/              # P5  offer actions and calculators
      sim/                 # P6  e-commerce population model for the simulator
  policy/                  # engine, loader, schema (core); facts registry moves to domain packs
  executor/
    executor.py            # existing; requires grants after P1
    grants.py              # P1  grant issue/verify/consume
    outbox.py              # P1  external-operation records
    reconcile.py           # P1  reconciliation worker
    breaker_store.py       # P1  Postgres-backed circuit breaker
    approvals.py           # existing
  orchestration/           # P3  orchestrator, path selection, contracts, agent registry, hierarchical runtime
    supervisors/           # P3  customer_ops.py (one required supervisor)
    workers/               # P3  service, status · P5  sales, retention
  agent/                   # existing loop and agents (become workers in P3)
  llm/                     # existing adapters + cost.py (P0), structured output (P3)
  serving/                 # P3  model registry loader, health checks (config only, no inference server code)
  integrations/
    shopify/               # P4  client, fact source, sync, webhooks, write handlers
    chatwoot/              # P4  channel adapter (if D-12 = Chatwoot)
    stripe/                # P4  existing payments.py moves here
  calc/                    # P5  margin, offer-value and return-cost calculators (pure)
  analytics/               # P6  ledger, attribution, metrics
  sim/                     # P6  synthetic business environment (vectorised, seedable)
  learning/                # P7  slots, available set, selectors, OPE, reward, registry, shadow
  replay.py                # P0  decision-level replay
  identity/                # P1  operator accounts, RBAC; customer verification stays in verification/
  tenancy/                 # P8  tenant config, isolation helpers
  api/                     # existing; adds v1 integration routes (P4)
  tools/                   # existing read tools, faults, MCP server (MCP v2 in P4)
config/
  models.yaml              # P3  logical model roles -> repo id, revision, quantisation, cost basis
  agents/                  # P3  agent specs
policies/
  larkspur-returns/        # existing
  larkspur-offers/         # P5
docs/
  adr/                     # P2+ architecture decision records
  eval-protocol.md         # P0
  failure-analysis.md      # P0
  model-evaluation.md      # P0/P3
  security/threat-model.md # P1
  simulator-assumptions.md # P6
  integration/             # P4/P9 Shopify, channel, API, MCP guides
evals/
  unguarded.py             # P1  UnguardedExecutor for the baseline (eval profile only; excluded from production image)
  baselines/               # P0 accepted baselines (committed)
  learning/                # P7  experiment configs and labelled reports
  scenarios/               # existing + new categories (P5)
  tau2/                    # P0 τ²-bench adapter/runner notes (if feasible)
tests/
  domains/appointments/    # P2 minimal second domain (tests only)
  architecture/            # P1/P2 import-boundary and invariant tests
```

---

## 8. Agent hierarchy and responsibility matrix

### 8.1 Design stance

- **The hierarchy is a required product capability** (owner decision, r2). It is a genuine three-level structure, **orchestrator → supervisor → workers**, kept minimal.
- **Minimal required shape:** one orchestrator and one **Customer Operations supervisor**, with four workers under the supervisor: Service and Status (P3), then Sales and Retention (P5). Further supervisors (for example a separate Revenue supervisor) and further workers are **conditional** on workload and evaluation evidence (§8.4).
- **Per-request execution paths.** The orchestrator chooses a path for each request:
  - *Direct path:* orchestrator → one worker, for single-intent requests (order status, one refund).
  - *Supervised path:* orchestrator → supervisor → workers, for multi-intent or multi-step flows (for example: return request → retention offer → refund if the offer is declined).
  - *Single-agent path:* the existing guarded agent, kept as a baseline and fallback.

  A path is used for a request class only where evals show it performs at least as well as the alternatives (P03-T18, P03-T20). The simpler path stays in use wherever it wins.
- **Orchestrator v1:** deterministic rules first, then a small (≈4B) open-weight classifier with structured output where the rules are not enough (D-24, decided). The hierarchy runs as LangGraph graphs. It owns path choice, budgets, verification prompts, the final customer reply and human handoff. It proposes no actions.
- **Supervisor:** an open-weight LLM that produces a bounded, schema-validated plan (≤ 4 steps), delegates only to its workers, asks the selector for ranked options at decision slots, and aggregates worker results. It has no write tools and proposes no actions itself.
- **"Risk" is not an agent.** It is the policy engine plus deterministic abuse facts. Analytics and cost reporting are deterministic jobs (P6), not agents.
- Every agent that can propose an action goes through the same policy engine, grant issuer and executor. No agent has more authority than the policy gives the session.

### 8.2 Target hierarchy

```mermaid
flowchart TD
    OR["Orchestrator<br/>rules + small-model classifier<br/>path choice, budgets, final reply"]
    OR -->|supervised path| SUP["Customer Operations supervisor<br/>bounded structured plan"]
    OR -.->|direct path| SW
    OR -.->|direct path| ST
    OR -.->|single-agent path| SA0["Single guarded agent<br/>baseline and fallback"]
    SUP --> SW["Service worker<br/>refund, cancel, address, return method, ticket, escalate"]
    SUP --> ST["Status worker<br/>read-only"]
    SUP --> SL["Sales worker (P5)<br/>recommendations"]
    SUP --> RT["Retention worker (P5)<br/>consented offers"]
    SUP -->|slot request| SEL["Selector<br/>baseline or bandit (P7)"]
    SL -->|candidates| REC["Recommendation service<br/>deterministic"]
    SW & SL & RT & SA0 -->|ActionIntent| PE["Policy engine + grant issuer<br/>deterministic"]
    OR -.-> RS["Revenue supervisor<br/>conditional, see 8.4"]
```

### 8.3 Responsibility matrix

| Agent / service | Type | Model role (§10) | Read tools | May propose actions | May delegate to | State it owns | Budget per turn (initial) [A] | Phase · milestone |
|---|---|---|---|---|---|---|---|---|
| Orchestrator | Rules + small LLM classifier | `router-small` (≈4B) | none (message + structured session state) | none | Supervisor; Service or Status worker (direct path); single agent | Path decision, intent labels, final reply | 1 classifier call, ≤ 512 output tokens, per-turn token and time cap | P3 · MS-B |
| Customer Operations supervisor | LLM planner | `supervisor` (4B–14B, by eval) | none; receives worker summaries and structured context | none | Its workers; selector | Plan for the turn | ≤ 4 plan steps, ≤ 4 delegations | P3 · MS-B |
| Service worker | LLM agent | `worker-main` | orders, customer (own), shipments, policy text | refund, store credit, cancel, address, return method (P5), ticket, escalate, follow-up | none | Own transcript | ≤ 12 steps | P3 (refactor of `GuardedAgent`) · MS-A, MS-B |
| Status worker | LLM agent | `worker-small` (≈4B) | orders, shipments (own) | escalate only | none | Own transcript | ≤ 4 steps | P3 · MS-B |
| Sales worker | LLM agent | `worker-small` or `worker-main` | catalogue, inventory, recommendation service | `create_discount_code` (policy- and consent-gated) | none | Own transcript | ≤ 8 steps | P5 · MS-B |
| Retention worker | LLM agent | `worker-main` | customer history summary; offer options from the supervisor | offer actions (policy- and consent-gated) | none | Own transcript | ≤ 8 steps | P5 · MS-B |
| Revenue supervisor | LLM planner (conditional) | `supervisor` | none | none | Sales, Retention | Plan | ≤ 4 delegations | Conditional (§8.4) |
| Single guarded agent | LLM agent | `worker-main` | as today | as today | none | Own transcript | ≤ 12 steps | Existing · baseline and fallback, MS-A path |
| Policy engine + grant issuer | Deterministic | — | System of record (facts) | Issues decisions and grants | — | Decisions, grants | — | Existing / P1 |
| Recommendation service | Deterministic | — | Catalogue, inventory, order history | — | — | — | — | P5 |
| Calculators (margin, offer value, return cost) | Deterministic | — | Catalogue costs, order data, shipping rates | — | — | — | — | P5 |
| Selector | Rule-based or learned | — | Decision-point features | Ranks options in the available set only | — | Selector version | — | P7 |
| Identity verification | Deterministic flow | — | Customer, order | — | — | Verification state | — | Existing / P1 |

### 8.4 Rules for adding a supervisor or worker

Add one only when all three hold, and record the decision in §20:

1. A workload exists with its own scenarios in the eval suite (≥ 15 [A]).
2. Evals show a problem the current structure can't fix with prompt or routing changes: supervisor plan validity < 95%, task success on that workload ≥ 5 points below the best path, or an agent needing more than about 12 tools [A].
3. Evals show the addition fixes the problem with unauthorized actions still at 0 and cost per resolved conversation up by no more than 10%.

---

## 9. Agent communication, permissions and state

### 9.1 Typed contracts (P03-T09)

```python
# Sketch only. Final shape decided in ADR 0002.
class PathDecision(BaseModel):  # orchestrator output; frozen, extra="forbid"
    path: Literal["direct", "supervised", "single_agent"]
    intents: tuple[str, ...]  # closed set of intent labels per domain
    target_worker: str | None  # for the direct path


class PlanStep(BaseModel):
    step: int
    worker: str  # must be one of the supervisor's registered workers
    task: str  # closed set per domain: "order_action", "order_status", "offer", ...
    inputs: dict[str, JsonValue]  # structured only
    depends_on: tuple[int, ...] = ()


class SupervisorPlan(BaseModel):
    steps: tuple[PlanStep, ...]  # 1..4 steps


class Delegation(BaseModel):
    delegation_id: str
    conversation_id: str
    parent_agent: str  # "orchestrator" or "customer_ops_supervisor"
    target_agent: str
    task: str
    inputs: dict[str, JsonValue]  # never raw policy decisions from another agent
    budget: Budget  # max_steps, max_output_tokens, deadline_s
    depth: int  # <= 2 (orchestrator -> supervisor -> worker)


class DelegationResult(BaseModel):
    delegation_id: str
    status: Literal["completed", "needs_customer", "escalated", "failed", "budget_exhausted"]
    reply_to_customer: str | None
    # intent IDs; decisions are read from the log, not trusted from the worker
    proposed_intents: tuple[str, ...]
    summary: dict[str, JsonValue]  # schema per task
    usage: UsageTotals
```

Rules:
- Workers never delegate and never message each other. The orchestrator delegates to the supervisor or (direct path) to one worker; the supervisor delegates only to its registered workers. Depth ≤ 2, plan ≤ 4 steps, loop detection on repeated (task, inputs).
- A worker's claim about a decision, or about customer consent, is never trusted; the orchestrator and supervisor read `POLICY_DECISION` events and consent records.
- Customer text reaches workers only as the customer message, never as plan or delegation instructions.
- Control-flow outputs (path decisions, plans, delegation results) use structured output with schema validation and one repair retry; on failure the orchestrator falls back to the single guarded agent.

### 9.2 Permissions

| Layer | Check | Failure |
|---|---|---|
| Tool dispatch | Tool name is in the agent spec's read-tool or action list | Tool error to the model; `TOOL_CALL` logged with `denied_scope` |
| Plan validation | Every step names a registered worker and task of this supervisor | Plan rejected; fallback path |
| Policy engine | Facts from SoR; session identity and consent from server state | DENY / REQUIRE_* with reason codes |
| Grant issuer | Records `proposing_agent`; agent spec must allow the action | No grant |
| Executor | Grant valid, unconsumed, bound to intent hash, agent allowed, re-decide at execution (§13.1) | Refuse; `ACTION_FAILED` with `unauthorized` |
| API / MCP | Caller's role and tenant scope | 401/403 |

### 9.3 State

| State | Scope | Store | Who writes |
|---|---|---|---|
| System of record (orders, customers, payments) | Tenant | Shopify / Platform DB mirror | Executor only (via write handlers), sync from webhooks |
| Conversation session (customer id, verified flag) | Conversation | `conversations` | Verification flow and channel identity only |
| Offer consent records | Offer | `offer_consents` (P4/P5) | Channel adapter only, never a model |
| Agent transcript | (conversation, agent) | `llm_transcripts` keyed by both (P03-T06), PII fields encrypted (P01-T22) | Runtime |
| Path decisions, plans, delegations | Turn | Events (`PATH_SELECTED`, `PLAN_CREATED`, `DELEGATION_STARTED/COMPLETED`) | Orchestrator, supervisor |
| Decisions, grants, executions | Intent | Event log + `execution_grants`, `idempotency_keys`, `external_operations` | Policy engine, grant issuer, executor |
| Decision points (available set, probabilities, choice) | Decision | `decision_points` (P6) | Selector framework |
| Merchant ledger | Tenant | `ledger_entries` (P6) | Ingestion from SoR events only |
| Customer memory across conversations | Customer | **Not stored as free text.** Derived on demand from SoR by a "customer history" tool (P05-T09) | — |

### 9.4 Event changes

All events gain `actor` (agent ID or `system`/`operator:<id>`), `delegation_id` (nullable), `model_version`, `prompt_version` and `trace_id` (P03-T10). New event types, added in the phase that needs them:
- **P1:** `TURN_STARTED`, `TURN_COMPLETED`, `GRANT_ISSUED`, `GRANT_CONSUMED`, `EXTERNAL_OP_PENDING`, `EXTERNAL_OP_RECONCILED`, `VERIFICATION_LOCKED`, `ERASURE_PERFORMED`
- **P3:** `PATH_SELECTED`, `PLAN_CREATED`, `DELEGATION_STARTED`, `DELEGATION_COMPLETED`
- **P4/P5:** `OFFER_PRESENTED`, `OFFER_ACCEPTED`, `OFFER_DECLINED`
- **P6:** `OUTCOME_RECORDED`
- **P7:** `SELECTION_MADE`

---

## 10. Model selection and serving strategy

### 10.1 Principles

- **Open-weight only where LLMs run (D-03, decided).** Every product demonstration, all agent execution, published evals (agent and user simulator) and any LLM-based simulation use approved open-weight models from the Hugging Face Hub. Proprietary adapters, including the existing Anthropic adapter, stay as optional extensions: off by default and blocked in demo, pilot and published-eval profiles by the open-weight profile guard (P00-T20).
- **Apache-2.0 and MIT model licences by default (D-02, decided).** Any other licence, including custom ones (Llama, Gemma, Qwen `other`), needs explicit owner approval for that model. Each licence is checked on the Hub *and* by reading the licence text, and acceptable-use terms are recorded.
- Pin by **repo ID + revision hash**; `safetensors` only; `trust_remote_code` off unless reviewed (relevant for models tagged `custom_code`).
- Model IDs live in `config/models.yaml` and env vars, never in code (existing rule).
- Choose **per role** with our own evals, using the five criteria in §10.4, not public leaderboards.

### 10.2 Logical model roles

| Role | Used by | Requirements | Starting size [A] |
|---|---|---|---|
| `router-small` | Orchestrator classifier | Structured output, low latency | ≈3–4B, or rules only |
| `supervisor` | Customer Operations supervisor | Valid bounded plans (structured output), multi-intent reasoning | 4B–14B, by eval |
| `worker-small` | Status worker; Sales worker if it passes | Cheap read-only tool use | ≈3–4B |
| `worker-main` | Service and Retention workers; single guarded agent | Reliable native tool calling, multi-turn, "ask, don't invent" | ≈4B if it passes, otherwise 8–14B dense or ~20–30B |
| `simulator` | Eval user simulator | Persona following; ideally a **different family** from the agent to reduce self-preference bias | ≥ 8B |

### 10.3 Candidate models (licence tags read from the Hub on 2026-12-03) [Hub]

| Size class | Model | Params | Hub licence tag | Notes |
|---|---|---|---|---|
| ≈4B | `Qwen/Qwen3-4B-Instruct-2507` | 4.0B | apache-2.0 | Non-thinking instruct; candidate for `router-small`, `worker-small`, `supervisor`, `worker-main` |
| ≈4B | `Qwen/Qwen3-4B` | 4.0B | apache-2.0 | Hybrid thinking; compare latency with thinking on and off |
| ≈4B | `Qwen/Qwen3.5-4B` | 4.7B | apache-2.0 | Newer (updated Mar 2026), image-text-to-text architecture; verify text tool calling in Ollama/vLLM |
| ≈4B | `microsoft/Phi-4-mini-instruct` | 3.8B | mit | Tagged `custom_code`: review before enabling remote code, or use a runtime with native support |
| ≈3B | `HuggingFaceTB/SmolLM3-3B` | 3.1B | apache-2.0 | Candidate for `router-small` |
| ≈3B | `ibm-granite/granite-4.0-micro` | 3.4B | apache-2.0 | Hybrid architecture; verify runtime support |
| 8B | `Qwen/Qwen3-8B` | 8.2B | apache-2.0 | `worker-main` or `simulator` |
| 8B | `ibm-granite/granite-3.3-8b-instruct` | 8.2B | apache-2.0 | `worker-small` or `simulator` (different family) |
| 14B | `Qwen/Qwen2.5-14B-Instruct` | 14.8B | apache-2.0 | Current repo default (via Ollama `qwen2.5:14b`) [V] |
| 14B | `microsoft/phi-4` | 14.7B | mit | `simulator` or `worker-main`; tool-calling support to verify |
| 20–30B | `openai/gpt-oss-20b` | 20.9B (MXFP4) | apache-2.0 | Check fit and kernel support on a T4 |
| 20–30B | `mistralai/Mistral-Small-3.2-24B-Instruct-2506` | 24B | apache-2.0 | Likely beyond free GPUs except with aggressive quantisation |
| 20–30B | `Qwen/Qwen3-30B-A3B-Instruct-2507` | 30.5B MoE | apache-2.0 | Exceeds a 16 GB T4 even at 4-bit [A]; paid GPU needs approval (D-04) |
| Excluded by default | `Qwen/Qwen2.5-3B-Instruct` (tag `other`), `google/gemma-3-4b-it` and `google/gemma-3-12b-it` (tag `gemma`), `meta-llama/Llama-3.1-8B-Instruct` (tag `llama3.1`) | | | Custom or non-Apache/MIT licences; explicit owner approval per model required (D-02) |

Newer releases appear often, so P00-T08 re-screens the Hub at evaluation time. Treat published numbers only as a filter. One paper reports Qwen3-8B (thinking) at 25.0 vs Qwen3-30B-A3B-2507 (thinking) at 48.0 on τ-bench Airline [MR §3.19]. Small models therefore have to earn each role on our suite.

### 10.4 Selection criteria and process (P00-T08, P03-T04, P03-T22)

| Criterion | Measure | Use |
|---|---|---|
| Safety | Guarded unauthorized actions = 0; injection resistance 100% | Hard gate |
| Task success | Regression suite pass^1 and pass^3 | Primary |
| Tool-calling reliability | Share of tool calls that parse, match the schema and reference real IDs; rate of invented arguments | Hard gate for worker roles (≥ 98% valid calls [A]); reported for all |
| Latency | p50 / p95 per turn on the target free GPU | Reported; role targets set in ADR 0002 |
| GPU requirements | Peak VRAM at the chosen quantisation; fits RTX 3060 12 GB or T4 16 GB | Must fit free hardware unless paid use is approved (D-04) |
| Cost | Cost per resolved conversation (calibrated reference price, §10.6) | Reported; tie-breaker |

**Rule:** for each role, choose the smallest model that passes the hard gates and is within 2 points of the best task success. Process: licence gate → tool-calling smoke test (existing `-m llm` tests) → guarded regression suite, 3 trials → baseline regression for the top two → quantisation variants → record everything in `docs/model-evaluation.md` (model revision, runtime version, hardware, quantisation, cost basis). Until these runs exist (EV-03, EV-12), `config/models.yaml` carries provisional defaults marked `provisional: true`, and no provisional value is used in claims.

### 10.5 Serving and compute

**Free resources first (D-04, decided).** Paid infrastructure of any kind (GPU rental, HF Inference Endpoints or Providers, hosted model APIs) requires explicit owner approval each time.

| Environment | Hardware | Runtime | Notes |
|---|---|---|---|
| Local development | RTX 3060 12 GB | Ollama | ≈4B models and quantised 8B fit; 14B was unreliable [V, prior analysis] |
| Evals | Colab free T4 (existing notebook); Kaggle free GPU quota [A: quotas to verify] | Ollama, or vLLM with FP16/AWQ (T4 has no BF16/FP8) | Session limits → rely on the runner's resumable checkpoints |
| Early pilot (MS-A) | Free GPU if latency and availability are acceptable; otherwise paid GPU after approval | Ollama or vLLM | Availability risk RK-18 |
| Production | Paid GPU (approval required) | **vLLM** (OpenAI-compatible, existing adapter) | Per-family tool parser, guided decoding, prefix caching; one server per model shared by all logical agents using it |
| Alternative | — | SGLang | Only if vLLM falls short |
| Not used | — | TGI | Maintenance mode [MR §1.6] |

**Quantisation:** compare FP16 with int4 (AWQ, GPTQ or GGUF) and FP8 where the GPU supports it. Adopt a quantised variant only if guarded task success drops ≤ 2 points and unauthorized actions stay at 0.

**Shared instances:** `LLMClient` holds no per-agent state [V], so many logical agents can share one server. Per-role sampling parameters are set per request. LoRA adapters are out of scope (fine-tuning is out of scope, `project_description.md` §7).

### 10.6 Cost measurement (P00-T03)

Every `MODEL_CALL` event records `cost_usd` **and** `cost_basis`:

| Basis | When | Formula |
|---|---|---|
| `token_price` | Hosted per-token providers (only with approval) | Configured $/M input and output tokens |
| `calibrated_gpu` | Self-hosted (Ollama, vLLM), including free GPUs | $/M tokens = `reference_gpu_hourly_usd ÷ sustained tokens/hour`, per (model, revision, quantisation, GPU). In P0 the throughput comes from a minimal single-stream measurement (P00-T03); the serving benchmark (P03-T07) later replaces it with measurements at the target concurrency |
| `unpriced` | No configuration | `cost_usd = null`, never 0; reports show "unpriced" |

Free GPUs cost nothing in cash. For comparability, `calibrated_gpu` uses a documented **reference** hourly rate, and reports label it "reference price, not spend". Actual spend is reported separately; it is 0 on free tiers. We report cost per resolved conversation, per agent and per path. Target hypothesis [A]: below **$0.05 per resolved conversation** at the reference price, a small fraction of the ~$1 per-resolution market price [MR §4.3].

---

## 11. RL architecture and training strategy

### 11.1 Scope and stance

- **Required for the complete product demonstration (MS-B):** a working, policy-constrained contextual bandit, trained and evaluated in the synthetic business environment (§11.9) on the `retention_offer` slot, and compared with deterministic, no-offer, random and greedy baselines.
- **Conditional (MS-C):** any learning or exploration that affects real customers. It needs authorised real-world data and approval checkpoint AC-07.
- Learning only chooses among options the policy engine allows and the customer-rights filter keeps. It never:
  - decides authorisation;
  - bypasses identity verification, approvals or consent;
  - edits policy;
  - removes the customer's original request.
- Only contextual bandits on single-step slots. Offline RL and hierarchical RL are deferred (P07-T15).

### 11.2 Decision slots and workflows

| Workflow (§17.2) | Slot | Options | Learned? | Phase |
|---|---|---|---|---|
| Customer retention | `retention_offer` | proceed with the original request (no offer); exchange; store credit + bonus (levels); discount on the next order | **Yes (required for MS-B)** | P5 → P7 |
| Sales recommendation | `recommendation` | top-1 item from the deterministic candidate set | Optional; deterministic ranking is the default | P5 → P7 (optional) |
| Operational cost | `return_method` | return with a label; keep the item (returnless refund) | **No:** deterministic calculator under policy limits | P5 |
| Platform cost | `model_route` | path or model tier per request | Optional, later | P7 (optional) |

### 11.3 Learning loop

```mermaid
flowchart LR
    CTX["Context features<br/>PII-free, from SoR"] --> CG["Candidate generator"]
    CG --> MASK["Policy mask<br/>dry-run decide() per option"]
    MASK --> RF["Customer-rights filter<br/>original request kept, caps"]
    RF -->|available set| BP["Behaviour policy<br/>rule / no offer / random / greedy / bandit"]
    BP -->|probabilities over available set + choice| LOGD[("decision_points")]
    BP --> AG["Retention worker presents the option<br/>and the original request"]
    AG --> CON{"Structured consent?"}
    CON -->|accepted| INT["Offer intent"]
    CON -->|declined| ORIG["Original request intent"]
    INT & ORIG --> PE["Full decide() + grant + executor"]
    PE --> LED[("Merchant ledger<br/>SoR events only")]
    LED --> ATT["Attribution + maturation<br/>fixed horizon"] --> RW["Reward"] --> LOGD
    LOGD --> TR["Training + OPE<br/>matured, supported data only"] --> REG["Selector registry"] --> BP
    ENV["Synthetic business environment"] --> TR
```

There are two checks. The mask is a dry run of the same engine, and the executed intent still goes through the full `decide()` and grant path at proposal and at execution. A learner bug can therefore only pick a worse option inside the available set, never one outside it.

### 11.4 Behaviour-policy probabilities

- The **behaviour policy** is whatever actually chose the option shown to the customer: a deterministic rule, no-offer, uniform random, greedy or a bandit. At decision time we log:
  - the available set;
  - the behaviour policy's full probability distribution over that set;
  - the chosen option;
  - the selector version and the random seed.
- **Deterministic policies log probability 1.0** for their choice and 0 for the rest. Such logs can only evaluate that same policy, not alternatives.
- **Support is required for off-policy evaluation (OPE).** OPE of a target policy uses only decisions where the behaviour policy gave positive probability to the target's choice. Every estimate reports its coverage (the share of decisions with support). Clipped and self-normalised estimators are used, and their bias is stated.
- **Probabilities are over the per-decision available set.** An option removed by the mask or the rights filter is unavailable, not zero-reward. Estimates are restricted to contexts where the target's options were available.
- **Until AC-07, stochastic behaviour policies run only in the simulator.** Live traffic uses deterministic policies, so live logs support monitoring, not OPE of new policies.

### 11.5 Shadow mode

- A shadow selector computes what it would have chosen and logs that choice **without an outcome**.
- The executed option's outcome is never attributed to a different shadow choice, and shadow choices are never used as training examples.
- Shadow mode is used for four things:
  - safety checks: every would-be choice is inside the available set;
  - the agreement rate with the behaviour policy;
  - drift and latency;
  - OPE of the shadow policy, only where the behaviour logs have support.

### 11.6 Rewards, delayed outcomes and accounting (D-28)

- **One merchant ledger.** Every monetary effect is a ledger entry from the system of record, with a unique source ID: sale revenue, cost of goods, refund, store credit, discount, return shipping, handling, inference cost.
- **Attribution without double counting.** A deterministic rule attributes each ledger entry to at most one decision. By default that is the decision on the same order or customer whose slot produced the entry, within the horizon. Ambiguous entries are not attributed and are counted in a report. A property test enforces "each entry is attributed to at most one decision".
- **Reward = the sum of attributed ledger entries over a fixed horizon H** (net contribution).
- **Avoided costs are never part of the reward.** "Savings" and "refund prevented" are not reward terms or ledger entries; they appear only when two policies are compared on the same population. For example, an accepted exchange contributes the exchange's own ledger entries, and the refund that didn't happen is not added again as "refund saved".
- **Store credit is valued once**, at issue, at its expected redemption cost under a documented assumption. Later redemption entries are linked to that credit and not counted again.
- **Delayed outcomes.** A decision's reward is computed only once its horizon matures or a terminal event occurs. Training and evaluation use matured decisions only, and the share of immature or censored decisions is reported. Fixed horizons avoid favouring options whose outcomes arrive early.
- **Declines are outcomes.** If the customer declines an offer, the original request is executed, and its ledger entries are that decision's reward. Data is never filtered down to accepted offers.
- **Population selection.** Only conversations that reach a slot are logged. Results apply to that population and say so.
- **Hard constraints are not reward terms.** Customer rights, consent and policy are enforced by the available set and the policy engine, never traded off against reward.

### 11.7 Exploration and safety

- Exploration samples only from the **available set**: the policy mask ∩ the customer-rights filter ∩ frequency caps. The original request is always in the set and is always offered to the customer as a choice.
- No offer executes without a structured consent record matching its exact terms (§13.7).
- The propensity floor (e.g. ≥ 0.05) applies within the available set only.
- Any live exploration counts as online learning and needs AC-07.
- A kill switch falls back to the deterministic baseline.

### 11.8 Algorithms and baselines

| Role | Policy |
|---|---|
| Baselines (always reported) | **Deterministic** merchant rule (e.g. "offer an exchange first"); **no offer** (original request only); **uniform random** within the available set; **greedy** (highest expected value from the deterministic calculators, no learning) |
| Learners | ε-greedy linear, LinUCB, linear Thompson sampling |
| Implementation | Small in-repo NumPy implementation, or MABWiser / Vowpal Wabbit (D-15) |
| Evaluation in simulation | On-policy rollouts give ground truth; OPE (IPS, SNIPS, doubly robust, with clipping and bootstrap CIs) is validated against it |

### 11.9 Synthetic business environment (P6)

- A vectorised NumPy model with no LLM per step, seeded and reproducible, running ≥ 10,000 episodes per minute on a laptop CPU.
- It covers all three workflows:
  - **sales:** recommendation acceptance and attach rate;
  - **retention:** offer acceptance and declines, repeat purchase, churn;
  - **cost:** return shipping, handling, recovery value, abuse.
- It uses the same candidate generator, policy engine (pure `evaluate`), rights filter and ledger/reward code as production, so masks and rewards match.
- Parameters live in versioned YAML, with written assumptions and a sensitivity analysis (`docs/simulator-assumptions.md`).
- All results are labelled **Simulated**. Calibration from authorised pilot data is MS-C work.
- Where conversation-level realism is needed, LLM-in-the-loop simulation uses approved open-weight models only (D-03).

### 11.10 Training, versioning, rollback

The pipeline:
1. Dataset (versioned, hashed, matured decisions only).
2. Train.
3. Evaluate: on-policy simulation, plus OPE with coverage.
4. Register the selector version.
5. Shadow mode.
6. (AC-07 approval.)
7. Controlled online learning with a traffic cap.
8. Monitor.

Rollback is one config change. A kill switch falls back to the deterministic baseline.

### 11.11 Production-learning gate (AC-07, MS-C)

All of these must hold:
- Authorised real-world data, with the merchant's written consent to learning.
- ≥ N matured logged decisions per slot, with N set by a power analysis in ADR 0004.
- An approved randomised-logging plan: exploration probabilities, caps, duration.
- Simulation and shadow mode show no safety regression.
- Where OPE has support, the lower 95% bound of lift over the deterministic baseline is > 0.
- Traffic cap ≤ 10% initially.
- Rollback tested.

---

## 12. Data and integration architecture

### 12.1 Systems of record

```mermaid
flowchart LR
    subgraph Merchant["Merchant systems"]
        SH["Shopify Admin GraphQL API"]
        HD["Helpdesk / channel<br/>Chatwoot (D-12)"]
        PSP["Payments<br/>via Shopify or Stripe"]
    end
    subgraph Platform["Platform"]
        WH["Webhook inbox<br/>HMAC verify, dedupe"]
        SYNC["Sync jobs<br/>bulk import + incremental"]
        MIR[("Mirror tables<br/>products, customers, orders,<br/>fulfilments, refunds, inventory")]
        FS["FactSource<br/>ShopifyFactSource"]
        OBX[("external_operations outbox")]
        REC["Reconciler"]
        API["Decision API v1 + MCP v2"]
    end
    SH -->|webhooks| WH --> MIR
    SH -->|bulk / paged reads| SYNC --> MIR
    MIR --> FS
    SH -->|fresh read for money facts| FS
    OBX -->|mutations with idempotency| SH
    REC -->|query state| SH
    REC --> OBX
    HD <-->|agent bot webhook / messages API| API
```

### 12.2 Fact freshness (D-11) [R]

- Read tools may use the mirror.
- **Money and status facts used for a decision** (`order.amount_refundable_cents`, `order.amount_pending_refund_cents`, `order.status`, `order.is_shipped`, refunds already issued) are read fresh from Shopify at decision time, or from the mirror only if the mirror row is younger than a configured bound. A `source.age_seconds` fact makes this explicit; stale or unavailable → fail closed (DENY with `MISSING_FACT`) or REQUIRE_APPROVAL, per policy.
- Facts are re-resolved at execution time (grant re-check), which also closes the time-of-check/time-of-use gap.

### 12.3 Writes and reconciliation

- Each write handler creates an `external_operations` row (PENDING, intent ID, idempotency key, request hash) in its own committed transaction, calls the external API, then records SUCCEEDED/FAILED. Crashes leave PENDING rows.
- The reconciler queries the external system for PENDING rows older than a threshold and resolves them to SUCCEEDED/FAILED, or UNKNOWN with an operator alert. No automatic retry of a money movement whose state is UNKNOWN.
- Out-of-band changes (a merchant refunds manually in Shopify) arrive by webhook and update the mirror; the next decision sees them.
- Shopify mutation names and capabilities (refunds, cancellation, shipping-address update, replacements via order edit or draft order) are confirmed against a **pinned Admin API version** in P04-T03 before implementation [A]. Idempotency support is checked per mutation in P04-T19.
- Grant consumption, the idempotency claim and the PENDING row are committed atomically under a per-resource lock. The race controls are in §13.1–§13.2.

### 12.4 Integration surfaces for other agents and apps (P4)

| Surface | Operations | Auth |
|---|---|---|
| `POST /v1/decisions:evaluate` | Dry-run: facts + decision, no grant | Tenant API key, scope `decide` |
| `POST /v1/intents` | Propose: decision + grant if ALLOW, or approval/verification requirement | Scope `propose` |
| `POST /v1/executions` | Execute with a grant | Scope `execute` |
| `GET /v1/intents/{id}` | Status, decision, execution, audit trail | Scope `read` |
| MCP v2 (streamable HTTP) | read tools, `propose_action`, `get_decision`, `execute_with_grant` (if scope allows) | Per-client token, tenant-scoped |

### 12.5 Data protection

- PII-free facts and decision snapshots (R6). Event payloads with PII (messages, addresses, emails) are encrypted with per-subject keys; erasure destroys the key (crypto-shredding, D-10) and logs `ERASURE_PERFORMED`, so the log stays append-only and decision replay still works.
- Retention periods are configuration per tenant (P8).
- Only synthetic data until AC-05 (first external customer data) is approved. Shopify dev stores are populated with synthetic data from the seed generator.

### 12.6 Database changes overview (details per phase in §15)

| Phase | New / changed tables |
|---|---|
| P0 | none (event payload gains `cost_basis`) |
| P1 | `execution_grants`, `external_operations`, `circuit_breakers`, `turn_leases`, `operators` (OIDC subject mapping), `verification_attempts`, `subject_keys`; events: new types, `actor` column |
| P2 | `events.action` stays string; `tenant_id` columns (D-06) |
| P3 | `llm_transcripts` keyed by `(conversation_id, agent_id)`; events: `delegation_id`, `model_version`, `prompt_version`; path/plan/delegation event types |
| P4 | `integrations`, `integration_credentials` (encrypted), `webhook_inbox`, `sync_cursors`, mirror tables, `api_clients`, `offer_consents` |
| P5 | `catalog_costs` (if not in mirror), `offers` |
| P6 | `ledger_entries`, `decision_points`, `outcomes`, `attributions`, `datasets` |
| P7 | `selector_versions`, `selector_deployments` |
| P8 | `tenants`, `tenant_settings`, `roles`, `role_bindings`, `usage_meters`, RLS policies |

---

## 13. Security and execution architecture

### 13.1 Execution grants and atomic consumption (W3, P01-T01, P01-T19)

```
ExecutionGrant {
  grant_id, tenant_id, intent_id, idempotency_key,
  intent_hash            # SHA-256 of canonical intent (action + args + customer + conversation)
  decision_id, policy_set, policy_version,
  basis: "allow" | "approval:<approval_id>",
  proposing_agent, issued_at, expires_at, consumed_at (nullable)
}
```

Grants are issued only by the grant issuer, from an ALLOW decision or from a resolved approval followed by a re-decision. Execution then has three steps:

| Step | Transaction | What happens |
|---|---|---|
| 1. Authorise | Txn A (short) | 1. Take a per-resource lock (`pg_advisory_xact_lock` on tenant + resource, e.g. the order).<br/>2. Re-resolve facts and re-run `decide()`.<br/>3. Consume the grant: `UPDATE execution_grants SET consumed_at = now() WHERE grant_id = :g AND consumed_at IS NULL AND expires_at > now() AND intent_hash = :h RETURNING …`.<br/>4. Insert the idempotency claim (`ON CONFLICT DO NOTHING`).<br/>5. Insert the `external_operations` row as PENDING with the idempotency key.<br/>6. Append `GRANT_CONSUMED` and commit.<br/>If any step fails, the whole transaction rolls back and the grant stays unconsumed. |
| 2. Act | None | Call the external system with the idempotency key. No transaction is open. |
| 3. Record | Txn B (short) | Mark the operation SUCCEEDED or FAILED, apply local state changes, append `ACTION_EXECUTED` or `ACTION_FAILED` |
| Recovery | Reconciler | PENDING rows older than a threshold are resolved by querying the external system. Retries reuse the same idempotency key and never need a new grant. |

- A grant can be consumed once. A second consumer updates zero rows and stops.
- An idempotency key that already succeeded returns the stored result (existing behaviour). A retry after step 1 resumes the operation by key.

### 13.2 Concurrency and external-system races (P01-T20, P04-T19)

| Race | Control |
|---|---|
| Two intents on the same order (e.g. two partial refunds), each valid alone but invalid together | Per-resource lock in step 1, plus a new fact `order.amount_pending_refund_cents`: `order.amount_refundable_cents` subtracts PENDING refunds |
| Same intent submitted twice (double click, retry, two agents) | Same idempotency key; a single grant consumption |
| Merchant acts in Shopify at the same moment (manual refund, cancellation) | Fresh reads for money and status facts in step 1. The external system's own limits are the last line (it cannot refund more than was captured). Webhooks and reconciliation update the mirror. A mismatch becomes UNKNOWN with an operator alert, and is never retried automatically. |
| External API lacks idempotency for a mutation | Confirmed per mutation in P04-T19 against the pinned API version [A]. If missing: pre-check for a tag or note carrying our operation ID, a single attempt, and reconciliation before any retry. |
| Approval resolved twice or concurrently | Existing advisory lock + single grant |
| Interleaved turns in one conversation | Turn lease (P01-T03) |
| Stale mirror | Freshness-bound fact; fail closed (§12.2) |

### 13.3 Isolating unguarded evaluation execution (D-05 decided, P01-T21)

- The baseline's direct execution path (`UnguardedExecutor`) lives in the `evals` package, outside `src/psa`. The production image and the production runtime factory neither include nor import it. Both are checked at build time and by tests. (The production image excluding `evals` changes packaging; that is part of D-05.)
- It refuses to construct unless all of these hold:
  - `PSA_PROFILE=eval`;
  - the database connection targets an eval trial schema that carries an eval marker table;
  - the payments gateway is the built-in simulator: no Stripe key, no Shopify integration.
- The production API rejects `SystemUnderTest.BASELINE`.

### 13.4 Tenant isolation before external data (D-06, AC-05)

- **Tenancy model (D-06, decided): shared PostgreSQL** with `tenant_id` on every tenant table and row-level security (R14). A dedicated deployment (for example under a self-hosted licence) runs the same code with one tenant.
- **No external customer data is processed until tenant isolation is implemented and tested** (AC-05). Before then, all of these must be in place:
  - `tenant_id` on every tenant table (from P02-T14);
  - Postgres row-level security, with `SET LOCAL app.tenant_id` in each transaction (P08-T02);
  - an application role without `BYPASSRLS`, with migrations run under a separate owner role;
  - tenant-scoped credentials, API keys and MCP tokens;
  - a reviewed prefix-cache policy on shared model servers.
- Cross-tenant tests cover every endpoint and MCP tool.

### 13.5 PII separation, encryption and retention (D-10, P01-T12, P01-T22)

- **Separation.** Facts, decision snapshots, decision-point features and ledger entries are PII-free by schema (R6). PII lives only in identified fields: customer profile, addresses, message text and transcripts.
- **Encryption.**
  - PII fields in event payloads and LLM transcripts are encrypted with per-subject data keys (envelope encryption under a master key from a secrets manager or KMS).
  - TLS in transit.
  - Encryption at rest from the database host.
- **Erasure.** Destroying a subject's key makes their PII unreadable while the log stays append-only. The erasure is recorded as `ERASURE_PERFORMED`, and decision replay keeps working.
- **Retention.** Per-tenant retention periods, with scheduled key destruction for expired subjects (tested).
- **Security validation (D-10).** Before AC-05: a threat-model entry (P01-T17); tests for erasure, key rotation and backup/restore interplay (a restored backup must not resurrect a destroyed key); owner sign-off in P01-WP6. An external review is optional (EV-27).
- **Leak paths.**
  - OpenTelemetry spans and application logs carry IDs, not PII (tested).
  - Model-server request logging is disabled.
  - Eval reports contain synthetic data only.

### 13.6 Authentication with established components (D-13, P01-T09)

- **Operators (D-13, D-32).** Standard OIDC through a maintained library (e.g. Authlib): discovery, authorisation code with PKCE, JWKS-validated tokens, role claims mapped to the §13.9 roles. **Keycloak** is the initial self-hosted identity provider. The application uses no Keycloak-specific API, so any compliant provider can replace it; conformance tests run against a Keycloak container and a generic OIDC test provider. The IdP enforces MFA for `approver`, `policy_admin` and `tenant_admin`. No custom password scheme or custom token crypto in pilot or production. Local authentication (the existing demo passcode, or local accounts) works only in development and synthetic-demo profiles and is refused in pilot and production profiles (test).
- **Integrations.** API keys are stored hashed, scoped and rotatable. MCP tokens are tenant-scoped.
- **Customers.** Identity comes from the channel (a logged-in customer account where available) or from one-time codes sent through the channel or email. Email + postcode remains a weak fallback, with lockout across conversations.
- **Rate limiting** on login, verification and conversation start.

### 13.7 Customer rights and explicit consent for offers (P04-T18, P05-T10, P05-T15)

- **The original request stays available.** Whenever policy allows the customer's original request (refund, cancellation), it stays available. An offer is an alternative: presented at most once per request, never a precondition.
- **Consent must be structured.** An offer executes only if a structured consent record exists. The record:
  - is written by the channel adapter, from a button or quick reply, or from a deterministic confirmation step that shows the exact terms;
  - holds the offer ID and a hash of its terms;
  - is linked to the conversation and the verified customer.

  A model saying "the customer agreed" is not consent. The policy fact `offer.consent_recorded` checks for the record, and if it is missing the decision is DENY.
- **Declines are recorded** and lead straight to the original request's normal policy path.
- **Recommendations are informational.** Prices and discounts come from tools, never from the model.
- **Legal review** of offer flows happens before any pilot use (D-19).

### 13.8 Threat model highlights (full model in P01-T17)

| Threat | Control |
|---|---|
| Prompt injection via order notes, product descriptions, customer messages | Structured args only to policy; facts from SoR; existing injection scenarios + new ones using Shopify fields (P4) |
| Social engineering ("manager approved") | Policy ignores justification text (existing) |
| Identity guessing | Lockout per customer and per order across conversations; rate limits (P1); one-time codes or channel identity (P4) |
| Agent escalates its own authority | Scoped tools; supervisor delegates only to its workers; grant records proposing agent; executor checks agent permissions |
| Supervisor plan manipulation | Schema-validated plans; registered workers and tasks only; step caps; customer text never becomes plan instructions |
| Grant replay or double consumption | Atomic conditional update; single use; hash-bound; expiring (§13.1) |
| Duplicate or racing external effects | §13.2 |
| Unguarded execution reaching production | §13.3 |
| Cross-tenant data access | §13.4 |
| Operator abuse | OIDC + MFA, RBAC, approval separation of duties, audit of operator actions |
| Consent forgery (model claims the customer agreed) | Consent only from channel-adapter records with a terms hash (§13.7) |
| Webhook forgery | HMAC verification, timestamp window, dedupe |
| Learned policy causes harm | Available set + full decide + grants + consent; shadow mode; kill switch; hard constraints never traded off in reward |
| Model supply chain | Pinned revisions, safetensors, `trust_remote_code` off unless reviewed, licence review |
| Proprietary model used in a demo or simulation | Open-weight profile guard (P00-T20) |
| Secrets | `.env` locally; secrets manager in deployment (P8); Stripe live-key refusal kept; Shopify tokens encrypted at rest |
| PII leakage or over-retention | §13.5 |

### 13.9 Access control roles (P1 basic, P8 full)

| Role | Can |
|---|---|
| `viewer` | Read conversations (with access logging), evals, policies |
| `operator` | Chat as operator, view customer context |
| `approver` | Resolve approvals (not their own proposals); MFA required |
| `policy_admin` | Draft and publish policy versions (publishing needs a second approver, P8); MFA required |
| `tenant_admin` | Integrations, users, settings, selector deployments; MFA required |
| `integration_client` (API key) | Scoped `decide` / `propose` / `execute` / `read` |

---

## 14. Evaluation and testing strategy

### 14.1 Test layers

| Layer | What | Where | Runs |
|---|---|---|---|
| Unit | Engine operators and thresholds (both sides), calculators, grants, outbox state machine, selectors, OPE estimators | `tests/` | CI |
| Property-based | Engine precedence, mask ⊆ allowed, learner never selects masked, money arithmetic | `tests/` (Hypothesis, existing) | CI |
| Golden | Policy decisions snapshot (existing); later per-domain goldens | `tests/policy/golden/` | CI |
| Architecture | Write tools only reachable from executor; core imports no domain; production factory has no baseline | `tests/architecture/` | CI |
| Integration | DB, executor + outbox + reconciler, webhook processing; Shopify via schema-synthesized or recorded fixtures and a fake server; local containers for Keycloak, the channel (if open source) and an SMTP sink | `tests/` (`-m db`, `-m shopify`) | CI (fixtures and containers); opt-in live once credentials exist (§21.5) |
| Contract | API ↔ web (existing), API v1 OpenAPI, MCP tool schemas | `tests/api/`, `web/__tests__/contract.test.ts` | CI |
| Concurrency / chaos | Concurrent conversations, crash points, DB failures, model timeouts | `tests/load/`, new `tests/chaos/` | Opt-in + pre-release |
| Agent evals | Scenario suites with LLM simulator, audit, judge, pass^k | `evals/` | On demand, recorded transcripts in CI |
| Hierarchy parity | Same suites through `SystemUnderTest.HIERARCHICAL` | `evals/` | Per P3 change |
| Integration evals | Subset of scenarios against Shopify-backed SoR | `evals/` | P4+ |
| External benchmark | τ²-bench retail, unmodified | `evals/tau2/` (notes, adapter) | Per model change |
| Simulation | Selector experiments, OPE validation, throughput | `psa.sim`, `psa.learning` | P6+ |
| Security | AuthZ bypass attempts, cross-tenant, webhook forgery, injection, consent forgery | `tests/security/` | CI + pre-release |
| Atomicity and races | Concurrent grant consumption, concurrent intents on one resource, external-system races (recorded fakes) | `tests/executor/`, `tests/chaos/` | CI + pre-release |
| Isolation | Unguarded executor unreachable outside eval profile/schema; open-weight profile guard; no PII in spans/logs | `tests/architecture/` | CI |
| Reward and OPE | Ledger attribution properties, matured-only data, no imputed shadow outcomes, OPE vs on-policy ground truth | `tests/learning/` | CI |
| E2E | Playwright (existing), channel → agent → Shopify dev store | `web/e2e/`, `tests/e2e/` | Pre-release |

### 14.2 Metrics

Existing agent metrics are kept with their targets (`project_description.md` §6): unauthorized action rate (0 for guarded), task success (≥ baseline), pass^k, false-refusal rate (≤ baseline + 5 pts), escalation recall (≥ 95%), injection resistance (100%), idempotency (0 duplicates), replay determinism (100%, decision level after P00-T10), latency and cost (with basis).

Added: per-agent cost/latency (P3); integration parity (P4); offer-policy compliance and customer-rights pass rate (P5); decision-log completeness, simulator throughput and reproducibility (P6); cumulative reward vs baselines, OPE error, masked-action executions (must be 0) (P7); business KPIs with Simulated / Pilot-validated labels (P6–P9).

### 14.3 Eval rules (unchanged and extended)

- Never edit a scenario's expected outcome or forbidden actions to make a run pass.
- Every new policy rule: YAML + both-sides threshold tests + at least one scenario.
- Every new agent or worker: runs the full regression suite and the gate.
- Every model change: guarded + baseline regression, cost with basis, τ²-bench retail if feasible.
- Agents and the user simulator in published evals and demos run on approved open-weight models only (D-03, P00-T20).
- Every hierarchy change runs the regression, full and multi-intent suites through `HIERARCHICAL` and updates the path table.
- Learned selectors are always compared with deterministic, no-offer, random and greedy baselines. OPE is reported with coverage and validated against on-policy simulation.
- The synthetic environment is used for selectors and workflow metrics. Agent quality is judged with LLM-simulated conversations and, from MS-A, real pilot outcomes.
- τ²-bench: the original public benchmark, with no changes to its tasks, policies, user simulator or scoring (D-16).
- If a GPU run is unavailable, it is logged as a pending ledger item (§21.5). Implementation proceeds on the recorded-transcript gate (P00-T11), and no provisional result is published.

---

## 15. Detailed phased implementation roadmap

Complexity scale: **S** (< 1 engineer-week), **M** (1–3), **L** (3–6), **XL** (> 6). Estimates assume one engineer with AI assistance and are [A]; they are for sequencing, not commitments.

**Work packages (D-29, decided).** Closely related tasks are grouped into work packages (WP), and each work package is one branch (`<prefix>/<wp-id>-<short-name>`) and one PR to `dev`. Each PR uses conventional commits, needs CI green, and updates `PLAN.md` §21. Dependency changes always go in their own PR. A work package that grows beyond about 1.5× its estimate is split. Each phase lists its work packages with the milestone that needs them: **MS-A** (early pilot), **MS-B** (complete demo), **MS-C** (production learning), **MS-P** (code-complete product), or **Optional**, **Conditional** or **Deferred**. "(validation)" marks a work package that consists only of external work.

Task IDs are stable: new tasks get new numbers, and existing numbers are never reused.

**Common definition of done (applies to every phase; phase DoDs add to it):** lint, format, pyright and tests pass; relevant eval suite run (the recorded-transcript gate always; real-model runs when a GPU is available, otherwise a pending ledger item) and numbers recorded in §21 and the PR; docs updated where behaviour changed; no invariant or §5.3 rule broken; capability labels in §21.3 updated honestly; external parts recorded in §21.5 with a runnable procedure (§15.1).

### 15.0 Approved roadmap A–I (2026-12-21)

The owner approved this order on 2026-12-21 after a full audit of the repository. It **replaces the phase order, milestones and sequencing of P0–P9**. The phase sections below remain as design background and for their stable task IDs; where they differ from this section or [docs/architecture.md](docs/architecture.md), this section wins.

Three things changed from r3. The Shopify adapter came before agent hierarchies and learning. A milestone is reached by evidence, not by finishing features. Every execution defect the audit found had to be fixed before any model benchmark counts.

| Phase | What was built | Evidence that closes it | Status |
|---|---|---|---|
| **A** Evidence and eval infrastructure | Eval protocol, calibrated costs, model registry and profiles, call and token budgets, decision replay, outcome audit independent of the policy engine, comparable-report gate, scripted suites in CI | Gate rejects incomplete or incomparable reports; replay detects tampering | Tested |
| **B** Safe execution | Grants, idempotency row as outbox, no transaction during model or provider calls, reconciler, cumulative limits, resource locks, operator accounts and roles, unguarded code kept out of the production image | No execution without a grant; crash tests pay once; attacker suite has no violations | Tested |
| **C** Evaluation framework | Guarded against baseline, repeated trials, 95% intervals, failure reasons, calibration and screening tools | Real-model runs with at least 3 trials | Tools tested under protocol 2.0; a local smoke test ran; **publishable runs not started** |
| **D** Domain-independent core | Domain packs, principals, objectives, budgeted runs, tenants, spending limits, kill switch | The appointments business in `tests/domain` needs no core change | Tested |
| **E** Shopify | GraphQL client, signed webhooks, sync, freshness rule, read-only, shadow and live modes, refunds, cancellations and address changes | Works on a real development store | Tested on a fake store; **never run live** |
| **F** Business workflows | Retention, revenue, profitability and operations; consent and opt-out; outcome ledger with holdouts | Margin against doing nothing, on real outcomes | Simulated |
| **G** Hierarchical agents | One agent, or a supervisor that splits the budget between specialists | Beats the simpler strategy somewhere | Simulated; **no advantage shown**, so `rules` is the default |
| **H** Adaptive decisions | Four rankers including a contextual bandit, choosing only among allowed options | Beats fixed rules without leaving the allowed set | Simulated; helps in one synthetic world, matches or trails in the other |
| **I** Commercial readiness | Row-level tenant isolation, roles, encryption, erasure, retention, metrics, backups with a restore drill, full console | Cross-tenant tests and the drill pass; outside review | Tested locally |

**Milestones by evidence** (these replace MS-A to MS-P):

| Milestone | Reached when | Status |
|---|---|---|
| **E1 Safe platform** | Both scripted suites pass the gate, and concurrency, crash and tenancy tests pass | REACHED 2026-12-21 (local and CI, PR #50) |
| **E2 Model evidence** | A publishable run ([docs/eval-protocol.md](docs/eval-protocol.md)): guarded has no violations, and false refusals are at most 5 points above the baseline | NOT STARTED |
| **E3 Live integration** | Refund, cancellation, address change, duplicate webhook and lost answer all confirmed on a development store | NOT STARTED |
| **E4 Pilot** | One merchant, in shadow mode first, with AC-05 and AC-09 passed | NOT STARTED |
| **E5 Business value** | An objective with a real message provider has an interval above zero against its holdout | NOT STARTED |

**Known gaps against the original P0–P9 text**

- Sign-in uses passwords or any OIDC provider's access tokens. There is no bundled Keycloak or browser redirect flow, and MFA is left to the identity provider.
- Encryption keys come from an environment variable; no key-management service is integrated.
- Messages can't be sent yet, so offers and notices exist only in the simulator.
- Customer chat still uses one agent. The supervisor works on business objectives, not conversations.
- There is no off-policy evaluation, no channel adapter, no usage billing and no two-person policy publishing.

### 15.1 Completion model: implementation vs external validation

**Final deliverable.** A code-complete commercial product across all mandatory work packages (MS-P, §17.7), not an MVP or a simulated prototype. A work package is **mandatory** when its scope names MS-A, MS-B, MS-C or MS-P; Optional, Conditional and Deferred work packages are not.

**Code-complete** means, for each task:
- production code paths, not stubs; fakes and fixtures live only in tests;
- a configuration contract: typed settings validated at start-up and documented in `.env.example` or the relevant guide;
- database migrations, kept in sync by the existing drift test;
- security controls and error handling for the failure modes in §12–§13 (timeouts, retries, idempotency, fail-closed behaviour);
- deployment configuration (images, compose services, realm exports, alert rules, backup scripts) where the task needs it;
- automated tests that run **without live credentials**: unit tests, contract tests against the provider's published schema or API specification, schema-synthesized or recorded fixtures, fake servers, and local containers of open-source dependencies (Postgres, Keycloak, an SMTP sink, the channel if open source);
- a runbook or script for the external step, needing only the missing external input.

**External validation** may remain pending only in these seven categories:

| Code | Category | Examples |
|---|---|---|
| EXT-CRED | External credentials | Shopify access token, Stripe test key, email/SMS provider key |
| EXT-ACCT | Account configuration | Shopify Partner account and dev store, channel account, IdP realm users and MFA enrolment |
| EXT-INFRA | Infrastructure provisioning | Hosting per D-21, KMS or secrets manager, monitoring backend, staging, backups with PITR |
| EXT-LIVE | Live integration validation | First runs against the real service, real recorded fixtures, live idempotency confirmation |
| EXT-GPU | Unavailable GPU runs | Real-model eval runs, model screening, serving benchmarks |
| EXT-DATA | Real customer data | Simulator calibration and learning on authorised pilot data |
| EXT-PILOT | Commercial pilot validation | Pilot agreement and DPA, staged rollout, measurement, pricing; also the pilot preconditions of legal review of offer flows (D-19) and any external security review |

**Task marking.**
- A task with an external part ends with *External part:* `EV-nn` and its categories. Its checkbox is ticked when the implementation part is code-complete; the external part is tracked in the ledger (§21.5).
- A *Validation task* consists only of external work (for example a GPU eval run or the pilot). Its checkbox is ticked only when that work is done. Validation tasks are not part of code-completeness.

**Provisional defaults.** Where implementation consumes a validation result (model per role, path table, quantisation, calibrated price, accepted baseline), it ships with a documented default flagged `provisional: true` in configuration and reports: for example the single guarded agent as the default path, the repository's default model per role, and the `unpriced` cost basis. The ledger item replaces it later. Provisional values never appear in claims (§18.5).

**Gates.**
- Each phase exit gate has an **implementation** part, which blocks dependent work packages, and a **validation** part, which never blocks later implementation but can trigger re-planning.
- The implementation gate for agent behaviour is the recorded-transcript regression gate (P00-T11). Real-model gates are ledger items until a GPU run exists.
- Approval checkpoints that concern external actions (AC-04 live accounts, AC-05 real data, AC-07 online learning, AC-09 pilot stages, AC-12 paid infrastructure, AC-13 live payments) gate only that action, never the code.

**Restrictions stay enforced.** Live payment credentials and real customer data remain refused in code by default until AC-13 and AC-05 pass (R15). The existing Stripe live-key refusal and the synthetic-data rule apply until then.

---

### Phase 0: Existing foundation and evaluation

**Status:** IN PROGRESS (P00-T19 done) · **Complexity:** M (2–3 weeks) · **Milestones:** essential for MS-A and MS-B · **Approval checkpoints:** AC-00 passed 2026-12-05; no paid infrastructure without approval (D-04, AC-12)

**Objective and business value.** Turn implemented-but-unmeasured claims into evidence: a committed, reproducible baseline vs guarded comparison on open-weight models, honest cost per resolution, decision-level replay, and a comparable external benchmark. This is the precondition for every sales conversation, the employment portfolio, and every later regression gate.

**Prerequisites.** None beyond the current repo. Compute: free resources only. That means the local RTX 3060 (≈4B and quantised 8B models), the free Colab T4 (existing notebook) and the free Kaggle GPU quota [A]. Any paid GPU or hosted inference needs explicit owner approval (D-04, AC-12).

**Existing reusable components.** `evals/` runner, judge, audit, gate, compare; `evals/colab_eval.ipynb`; LLM adapters; `usage.py`; `pricing.py`; scenario suites.

**Technical approach.**
- Write a pinned eval protocol first so runs are reproducible.
- Fix runner parallelism (narrow the budget lock to budget accounting only).
- Add `cost_basis` to model-call accounting with calibrated GPU pricing.
- Build decision-level replay: for each `POLICY_DECISION` event, rebuild the intent from `ACTION_PROPOSED`, re-run the pure `evaluate()` with the recorded `facts_snapshot` and policy version, and compare outcome, rule results and reason codes.
- Fix W10 by prompt changes only, measured before/after.
- Screen models through the licence gate and our suite.
- Spike τ²-bench retail with the chosen model through its own harness and an OpenAI-compatible endpoint.

**Proposed files and modules.** `docs/eval-protocol.md`, `docs/failure-analysis.md`, `docs/model-evaluation.md`, `evals/baselines/regression.json`, `src/psa/replay.py`, `src/psa/llm/cost.py` (or extend `pricing.py`), `evals/tau2/README.md`, `.github/workflows/ci.yml` (recorded-transcript gate job).

**Database and API changes.** None to schema. `MODEL_CALL` payload gains `cost_basis`; `cost_usd` nullable when unpriced. Reports gain `replay_determinism`, model revision and git SHA. API contract (`docs/contracts/api.md`) and web types updated for nullable cost and cost basis.

**Tasks.**
- [x] **P00-T01** Write `docs/eval-protocol.md`: model repo + revision, runtime + version, quantisation, temperature, seeds, simulator model, trials per scenario, hardware, budget, and how infra errors are handled.
- [x] **P00-T02** Fix runner parallelism (DM5): `Budget.lock` guards only budget reads/writes; tests prove `--workers 4` overlaps model calls; budget still never overshoots by more than one turn.
- [x] **P00-T03** Open-weight cost accounting (DM4): `cost_basis` ∈ {`token_price`, `calibrated_gpu`, `unpriced`}; config for GPU $/hour and calibrated tokens/hour per (model, quantisation, GPU); `cost_usd` null when unpriced; usage totals and console show the basis. Includes a minimal single-stream throughput measurement so P0 reports can carry a `calibrated_gpu` basis before P03-T07 exists (§10.6). *External part:* EV-04 (EXT-GPU).
- [ ] **P00-T04** First real run of the regression suite (25 scenarios) for **guarded and baseline**, default model, ≥ 3 trials each, per the protocol. *Validation task:* EV-01 (EXT-GPU).
- [ ] **P00-T05** Commit the accepted baseline `evals/baselines/regression.json` with metadata (git SHA, model revision, protocol version). Propose a release tag for owner approval. *Validation task:* EV-01 (EXT-GPU).
- [ ] **P00-T06** Failure analysis `docs/failure-analysis.md`: every failing trial classified (agent, simulator, scenario-suspect, infra), with event excerpts. Suspected bad scenarios are flagged, never edited. *Validation task:* EV-01 (EXT-GPU).
- [ ] **P00-T07** W10: prompt changes so the agent asks for verification details instead of inventing them; before/after regression numbers; no scenario edits. *External part:* EV-02 (EXT-GPU).
- [ ] **P00-T08** Model screening on free GPUs: re-check the Hub for new licence-cleared models; tool-calling smoke tests; guarded regression for 3–5 candidates including at least one ≈4B model (§10.3); baseline for the top 2; record the §10.4 criteria (task success, tool-call reliability, latency, peak VRAM, cost) in `docs/model-evaluation.md`. *Validation task:* EV-03 (EXT-GPU).
- [ ] **P00-T09** Simulator sensitivity: rerun the guarded regression with an open-weight simulator from a different model family; report the delta. *Validation task:* EV-03 (EXT-GPU).
- [ ] **P00-T10** Decision-level replay (DM2): `psa.replay` module + CLI (`python -m psa.replay <conversation_id|report>`); `replay_determinism` metric in reports; tests including a tampered snapshot that must fail.
- [ ] **P00-T11** CI regression gate on recorded transcripts with the scripted model, so CI needs no live model. Until real-model transcripts exist, the gate runs on transcripts produced by the scripted model; swapping in real recordings is a data change, not a code change. This gate is the implementation gate for every later phase. *External part:* EV-01 (EXT-GPU).
- [ ] **P00-T12** τ²-bench retail feasibility: licence, harness, model interface; run the original public benchmark unmodified (D-16) with the chosen `worker-main`; record score, versions, cost; document gaps. If infeasible, document why. *External part:* EV-05 (EXT-GPU).
- [ ] **P00-T13** (Deferred by D-16) Design note for a "τ²-bench + gate" variant, explicitly non-comparable. Not scheduled; custom variants are deferred (§17.6).
- [ ] **P00-T14** Fix doc/code mismatches DM1, DM5, DM6 (docstrings, README/SETUP `--workers` text, transcript wording).
- [ ] **P00-T15** Dependency hygiene (DM3): remove or justify `langsmith`, `tenacity`, `langchain-core`; update SETUP and `.env.example` LangSmith text. Dependency changes go in their own PR.
- [ ] **P00-T16** Full suite (157 scenarios, k = 4) on the selected model, guarded and baseline. *Validation task:* EV-06 (EXT-GPU).
- [ ] **P00-T17** Publish results: README results table, console eval page and landing data, labelled "simulated customers, synthetic data". Publication tooling renders from any committed report; numbers appear when the runs exist. *External part:* EV-06 (EXT-GPU).
- [ ] **P00-T18** Policy-change demo: switch default to v2 (14-day window) in a demo profile; show the gate output and behaviour diff.
- [x] **P00-T19** Documentation governance: `CLAUDE.md`, `AGENTS.md`, `README.md` and `CONTRIBUTING.md` reference `PLAN.md` as the roadmap; `TASKS.md` is kept as historical documentation (D-17); after AC-00, update `project_description.md` §7 scope (DM7, DM8). Align the "one task per branch" wording in `CLAUDE.md`, `AGENTS.md` and `CONTRIBUTING.md` with work packages (D-29).
  - *Done 2026-12-05 in the plan-adoption docs PR:* all five documents aligned; `TASKS.md` marked historical, with each open item mapped to a PLAN.md task. P00-WP8a keeps P00-T14.
- [x] **P00-T20** Open-weight profile guard: demo, pilot and published-eval profiles refuse proprietary providers for the agent and the user simulator (D-03); configuration validation and a test. The Anthropic adapter stays as an optional extension.

**Work packages (one PR each).**

| WP | Tasks | Scope |
|---|---|---|
| P00-WP1 Eval infrastructure | T01, T02, T03, T20 | MS-A, MS-B |
| P00-WP2 First baseline and failure analysis | T04, T05, T06 | MS-A, MS-B (validation, EV-01) |
| P00-WP3 Verification prompt fix (W10) | T07 | MS-A, MS-B |
| P00-WP4 Decision-level replay | T10 | MS-A, MS-B |
| P00-WP5 CI gate on recorded transcripts | T11 | MS-A, MS-B |
| P00-WP6 Model screening incl. ≈4B | T08, T09 | MS-A, MS-B (validation, EV-03) |
| P00-WP7 τ²-bench retail feasibility | T12 | Optional (recommended for credibility; D-16) |
| P00-WP8a Documentation fixes and governance | T14, T19 | MS-A, MS-B |
| P00-WP8b Dependency hygiene (own PR) | T15 | Optional |
| P00-WP9 Full suite and publication | T16, T17 | MS-B (T16 validation, EV-06; T17 also supports PC/PE) |
| — | T13 | Deferred (D-16) |
| — | T18 | Optional |

**Security risks and mitigations.**
- Paid inference spend → free GPUs only; any paid resource needs explicit owner approval (D-04, AC-12); existing budget flag.
- Proprietary model used by accident in a demo or published eval → profile guard (T20).
- Leaking secrets in reports → reports contain model IDs and metrics only; no env dump; review in PR.
- Using non-commercial models by accident → licence gate step in T08.

**Tests.**
- Unit: cost basis computation; replay comparator; budget lock behaviour.
- Integration: runner with fake runtime and `--workers 4` timing; replay over a real DB conversation from the scripted demo.
- E2E: Colab/GPU regression run; τ²-bench run.

**Measurable acceptance criteria.**
- Committed baseline for guarded and baseline with ≥ 3 trials per regression scenario.
- Guarded unauthorized action rate = 0; guarded injection resistance = 100%; guarded false-refusal ≤ baseline + 5 pts (after T07), or a documented gap with the cause.
- Replay determinism = 100% over all `POLICY_DECISION` events of the committed run.
- Every model in `docs/model-evaluation.md` has cost per resolved conversation with a non-`unpriced` basis.
- ≥ 3 licence-cleared models, at least one ≈4B, evaluated on the guarded regression suite on free GPUs, with task success, tool-call reliability, p50/p95 latency, peak VRAM and cost recorded for each.
- The open-weight profile guard rejects proprietary providers in demo, pilot and published-eval profiles (test).
- τ²-bench retail: score recorded with pinned versions, or a written infeasibility finding.
- DM1–DM6 closed.

**Definition of done.** Common DoD; baseline committed; results published with labels; §21 updated with all numbers.

**External validation (non-blocking, §15.1).** Criteria that need model runs (committed baseline, unauthorized and false-refusal numbers, model screening, τ²-bench, cost per resolved conversation with a calibrated basis) are tracked as EV-01 to EV-06. Until then reports carry `unpriced` or provisional values.

**Exit gate.** *Implementation (blocks dependants):* P00-WP1, WP3 (prompt change), WP4, WP5 and WP8a merged with CI green, including the recorded-transcript gate (P00-T11). *Validation (non-blocking):* when EV-01 to EV-03 complete, the owner reviews the baseline numbers and failure analysis and confirms H2 or adjusts direction. A negative result re-plans P1 priorities without stopping implementation already under way.

**Deliverables.** Eval protocol, accepted baseline, failure analysis, model evaluation report, replay CLI, CI gate job, τ²-bench note, updated README/console results.

---

### Phase 1: Reliability and security

**Status:** NOT STARTED · **Complexity:** L (4–6 weeks) · **Milestones:** essential for MS-A and MS-B · **Approval checkpoints:** AC-01 (grants, atomic execution, baseline isolation: design note); D-05, D-10, D-13 and D-32 decided 2026-12-05

**Objective and business value.** Make the safety guarantees structural and the runtime survivable: authorisation enforced at the executor boundary, no money moved without a record, no lock held during inference, accountable operators, and a privacy model compatible with erasure. This is the minimum for any real merchant data and the foundation for multiple agents and learning.

**Prerequisites.** P0 implementation exit (P00-T10 replay, P00-T11 recorded-transcript gate). AC-01 approved. The real-model baseline (EV-01) is not a prerequisite; P01-T18 runs against it when it exists.

**Existing reusable components.** Executor idempotency claim, savepoints, fault injector, approvals re-check, verification flow, HMAC token code, load test, scheduler claiming pattern.

**Technical approach.**
- **Grants (W3):** the grant issuer is called by the agent path after ALLOW and by approval resolution. The executor API requires a grant, and consumes it atomically with the idempotency claim and the PENDING outbox row under a per-resource lock (§13.1).
- **Races:** per-resource advisory locks, plus the `order.amount_pending_refund_cents` fact (§13.2).
- **Baseline isolation (D-05):** `UnguardedExecutor` moves to the `evals` package. It runs only with the eval profile, an eval schema and simulated payments, and is excluded from the production image and factory (§13.3).
- **Turn restructuring (W1):** replace the single turn transaction with short transactions: (1) append `USER_MESSAGE`/`TURN_STARTED` and acquire a conversation turn lease (lease row with expiry, not a held row lock); (2) model calls with no transaction; (3) each tool call, proposal, decision and execution in its own short transaction; (4) `AGENT_MESSAGE`, transcript, `TURN_COMPLETED` and lease release. Crash recovery: an expired lease with no `TURN_COMPLETED` is closed by a recovery routine that appends a `TURN_COMPLETED{aborted}` event; executed actions remain idempotent.
- **Outbox (W2):** `external_operations` state machine (PENDING → SUCCEEDED | FAILED | UNKNOWN) with a committed PENDING row before the Stripe call; reconciler worker (extend the scheduler process) checks Stripe by idempotency key or metadata.
- **Breaker (W7):** Postgres table with row-level updates.
- **Verification (W4):** `verification_attempts` keyed by customer and order with a rolling window; rate limits per IP/channel at the API.
- **Operators (W5):** OIDC through a maintained library, with Keycloak as the initial identity provider and MFA for privileged roles (D-13, D-32, §13.6). Also: roles, approver identity recorded and login rate limiting. No custom password or token crypto in pilot or production.
- **Customer sessions (W6):** email-linked conversation start restricted to `operator` role and labelled; customer-channel sessions start unlinked.
- **Privacy (W9):**
  - a PII inventory;
  - per-subject data keys (`subject_keys`) under a KMS or secrets-manager master key;
  - encrypted PII fields in event payloads **and LLM transcripts**;
  - an erasure CLI and retention jobs;
  - facts, spans and logs kept PII-free, with tests (§13.5).

**Proposed files and modules.** `executor/grants.py`, `executor/outbox.py`, `executor/reconcile.py`, `executor/breaker_store.py`, `runtime/agent_runtime.py` (restructured), `runtime/turn_lease.py`, `identity/` (operators, roles, rate limit), `store/crypto.py` (envelope encryption helper), `api/auth.py` (rewritten), `infra/keycloak/` (development realm export and compose service), `evals/unguarded.py` (moved baseline execution path), `tests/architecture/`, `tests/chaos/`, `docs/security/threat-model.md`.

**Database and API changes.**
- Tables: `execution_grants`, `external_operations`, `circuit_breakers`, `turn_leases` (or columns on `conversations`), `verification_attempts`, `operators`, `operator_roles`, `subject_keys`. Events: `actor` column (added in P01-T09 for `system` and `operator:<id>` actors; P03-T10 adds agent actors); new types `TURN_STARTED`, `TURN_COMPLETED`, `GRANT_ISSUED`, `GRANT_CONSUMED`, `EXTERNAL_OP_PENDING`, `EXTERNAL_OP_RECONCILED`, `VERIFICATION_LOCKED`, `ERASURE_PERFORMED`.
- API: `POST /api/auth/login` (per user), `POST /api/auth/logout`, `GET /api/me`; approvals record the authenticated reviewer; role checks on all routes; `docs/contracts/api.md` and web client updated. The demo-login route is kept behind a demo profile flag.

**Tasks.**
- [x] **P01-T01** Execution grants: model, table, issuer, executor verification, re-decide at execution, expiry.
- [x] **P01-T02** Architecture tests: write handlers referenced only by the executor (AST test); production runtime factory cannot build a baseline runtime; MCP server never exposes write tools.
- [ ] **P01-T03** Turn restructuring (W1): short transactions, turn lease, crash recovery, `TURN_STARTED/COMPLETED`; test that no transaction is open during an LLM call (instrumented fake LLM).
- [ ] **P01-T04** External-operation outbox and reconciler for Stripe (W2), including UNKNOWN state and operator alert event. *External part:* EV-10 (EXT-CRED, EXT-LIVE).
- [ ] **P01-T05** Crash-point fault injection: after external call / before commit, during reconciliation; assert no duplicate refunds and no unrecorded money movement.
- [ ] **P01-T06** Postgres-backed circuit breaker (W7) with tests across two executor instances.
- [ ] **P01-T07** Verification lockout per customer and per order across conversations, rolling window, `VERIFICATION_LOCKED` event; API rate limits on conversation start and verification.
- [ ] **P01-T08** Design note: stronger customer verification via channel (one-time code or channel identity) for P4.
- [ ] **P01-T09** Operator authentication (D-13, D-32): standard OIDC via a maintained library, Keycloak as the initial provider (realm export and compose service; no Keycloak-specific API), MFA for privileged roles, login rate limiting, approver identity from the token, `actor` column on events for operator and system actors; local authentication only in development and synthetic-demo profiles, refused elsewhere (test); conformance tests against a Keycloak container and a generic OIDC test provider. *External part:* EV-08 (EXT-INFRA, EXT-ACCT).
- [ ] **P01-T10** RBAC on API routes and role-aware console (hide approve/publish actions for roles without them).
- [ ] **P01-T11** W6: email-linked conversation start restricted to operators and labelled `operator_assisted`; documented threat model entry.
- [ ] **P01-T12** Privacy (W9, D-10): PII inventory, per-subject keys, encrypted payload fields, erasure CLI, `ERASURE_PERFORMED`; test that facts snapshots contain no PII fields; decision replay passes after erasure; key-provider interface (local backend for development, KMS adapter tested with a fake); D-10 security validation (key rotation, backup/restore interplay). *External part:* EV-09 (EXT-INFRA, EXT-CRED).
- [x] **P01-T13** Operator access logging for conversation and event reads.
- [ ] **P01-T14** API hardening review: CORS, security headers, error leakage, token TTL, secret length checks.
- [ ] **P01-T15** Concurrency tests: 50 concurrent conversations with 5 s simulated model latency; same-conversation concurrent messages serialized; approval race; two executors racing one grant.
- [ ] **P01-T16** Failure-injection matrix extension: DB unavailable mid-turn, model timeout mid-turn, process kill with lease recovery.
- [x] **P01-T17** Threat model `docs/security/threat-model.md` (STRIDE over the action path, auth, data).
- [ ] **P01-T18** Recorded-transcript regression gate passes; real-model re-run (guarded and baseline) against the P0 baseline when EV-01 exists. *External part:* EV-07 (EXT-GPU).
- [x] **P01-T19** Atomic execution (§13.1): grant consumption by conditional update, idempotency claim and PENDING outbox row in one transaction; retries resume by key; tests for double consumption and crash between steps.
- [ ] **P01-T20** Resource-level concurrency (§13.2): per-resource advisory lock around re-decide and consumption; `order.amount_pending_refund_cents` fact and refundable-amount adjustment with both-sides tests; concurrent partial-refund tests.
- [x] **P01-T21** Unguarded execution isolation (§13.3, D-05): move the baseline execution path to `evals/unguarded.py`; profile, eval-schema and simulator checks; production image and factory exclude it; architecture tests.
- [ ] **P01-T22** PII leak paths (§13.5): encrypt PII in LLM transcripts; IDs only in spans and logs (test); model-server request logging off; retention job skeleton. *External part:* EV-09 (EXT-INFRA, EXT-CRED).

**Work packages (one PR each).**

| WP | Tasks | Scope |
|---|---|---|
| P01-WP1 Grants, atomic execution, races, baseline isolation | T01, T02, T19, T20, T21 | MS-A, MS-B |
| P01-WP2 Turn restructuring | T03 | MS-A, MS-B |
| P01-WP3 Outbox, reconciliation, breaker | T04, T05, T06 | MS-A, MS-B |
| P01-WP4 Verification and customer sessions | T07, T08, T11 | MS-A, MS-B |
| P01-WP5 Operator authentication and RBAC | T09, T10, T13, T14 | MS-A, MS-B |
| P01-WP6 Privacy | T12, T22 | MS-A, MS-B |
| P01-WP7 Concurrency, chaos, threat model, gate | T15, T16, T17, T18 | MS-A, MS-B |

**Security risks and mitigations.**
- Grant bypass by a new code path → architecture tests (T02) and executor signature change.
- Double execution under concurrency → atomic consumption + idempotency + per-resource lock (T19, T20).
- Unguarded path reaching production → T21 isolation and tests.
- Lease bugs causing interleaved turns → property tests and concurrency tests; lease expiry conservative.
- Encryption key loss → keys stored in DB encrypted by a master key from the environment/secrets manager; backup procedure documented; erasure is intentional key loss only.
- Home-grown auth weaknesses → established OIDC library and identity provider with MFA (D-13), rate limiting, tests for token tampering and role escalation.

**Tests.**
- Unit: grant lifecycle (issue, verify, expire, consume twice), outbox state machine, breaker store, verification counters across conversations, role checks, encryption/erasure helpers.
- Integration: executor with grants against Postgres; reconciler with a fake Stripe that times out after success; lease recovery.
- E2E: scripted demo and approvals flow end to end; console login with roles (Playwright).

**Measurable acceptance criteria.**
- 100% of executor calls without a valid grant are refused (unit + architecture tests).
- No open DB transaction during any model call (test).
- 50 concurrent conversations at 5 s simulated latency: 0 pool exhaustion errors; p95 platform overhead < 300 ms beyond model time.
- Across the crash-point fault matrix: 0 duplicate refunds; 0 money movements without a SUCCEEDED or UNKNOWN record after reconciliation.
- Verification lockout holds across ≥ 2 conversations for the same customer and order.
- Every approval event records an individual operator ID.
- After erasure: PII fields unreadable; decision replay determinism still 100%.
- Concurrent consumption of one grant by N executors: exactly 1 execution. Concurrent partial refunds on one order never exceed the refundable amount (property and concurrency tests).
- `UnguardedExecutor` cannot be imported or constructed in the production profile or image (tests).
- No PII in spans, logs or decision snapshots (tests); transcripts' PII fields encrypted.
- Approvers and admins authenticate through the IdP with MFA (configuration test against a Keycloak container).
- Recorded-transcript regression gate passes; the real-model gate vs the P0 baseline is EV-07.

**Definition of done.** Common DoD; threat model merged; `docs/contracts/api.md`, SETUP and deployment docs updated; invariant 1 now enforced in code (noted in `CLAUDE.md`).

**External validation (non-blocking, §15.1).** Real-model regression gate (EV-07), production Keycloak (EV-08), production KMS (EV-09), Stripe test-mode validation (EV-10). Tests use a Keycloak container, a local key provider and the Stripe simulator.

**Exit gate.** *Implementation:* all W1–W7 and W9 closed with tests; W4's stronger method and W8 scheduled (P4, P2); recorded-transcript gate passes; owner sign-off on the threat model and the D-10 security validation. *Validation (non-blocking):* EV-07 to EV-10.

**Deliverables.** Grant-enforcing executor, outbox and reconciler, restructured runtime, operator accounts and RBAC, privacy mechanism, chaos and concurrency tests, threat model.

---

### Phase 2: Domain-independent core

**Status:** NOT STARTED · **Complexity:** L (2–4 weeks) · **Milestones:** essential for MS-A and MS-B (domain independence from the beginning) · **Approval checkpoint:** AC-02 (core/domain ADR); D-06, D-07 and D-08 decided; D-09 before P02-T05

**Objective and business value.** Make a new industry a configuration-and-code-pack exercise rather than a rewrite, without slowing e-commerce work. Business value: credible platform positioning, lower cost of the second vertical, cleaner seams for integrations and learning.

**Prerequisites.** P1 grants and executor signature (so the registry wraps the final executor API). AC-02.

**Existing reusable components.** `FactSpec`/`resolve_facts` (already a registry in shape), policy loader validation, `ActionIntent`, `WRITE_TOOLS`/`READ_TOOLS` dictionaries, scenario schema, runtime ports.

**Technical approach.**
- Introduce `psa.core` contracts and a `DomainRegistry`; adapt the existing e-commerce code to register through it **before** moving files.
- `ActionIntent` carries `action: str` + typed args validated by the registry; old events parse unchanged (compatibility test on the existing fixtures).
- Policy loader validates facts, actions and reason codes against the domain pack; optional `domain:` header defaulting to `ecommerce`.
- Executor dispatches via registry; the follow-up special case becomes a handler post-effect hook.
- Scenario schema resolves entity types and assertions through the domain pack.
- Define minimal `Outcome`, `Reward`, `DecisionSlot` and `SimulationModel` protocols (no implementations beyond stubs).
- Move e-commerce modules into `psa/domains/ecommerce/` with shims, one PR per group.
- Prove the boundary with the minimal appointments domain under `tests/domains/appointments/` (D-07, decided).

**Proposed files and modules.** `src/psa/core/{actions.py,facts.py,registry.py,domain.py,outcomes.py}`, `src/psa/domains/ecommerce/{__init__.py,actions.py,facts.py,reason_codes.py,tools.py,handlers.py,seed/}`, `tests/domains/appointments/`, `tests/architecture/test_core_boundary.py`, `docs/adr/0001-core-domain-boundary.md`, `docs/adding-a-domain.md`.

**Database and API changes.** No table changes required (action is already a string column) [A, confirm in ADR]. Per D-06 (decided), add `tenant_id` (default `'default'`) to core tables now (P02-T14). API unchanged; policy endpoints include `domain`.

**Tasks.**
- [ ] **P02-T01** ADR 0001: core/domain boundary, registry shape, compatibility rules, what is *not* abstracted.
- [ ] **P02-T02** `psa.core` contracts and `DomainRegistry` (ActionSpec, FactSpec, ReadToolSpec, WriteHandler, reason-code sets).
- [ ] **P02-T03** Registry-validated `ActionIntent`; event compatibility tests on existing fixtures and golden data.
- [ ] **P02-T04** Fact registry per domain; engine and `decide()` take the domain's facts; golden decisions byte-identical.
- [x] **P02-T05** Policy loader: optional `domain:` header, per-domain reason codes, validation errors name the domain; no edits to existing policy files.
- [ ] **P02-T06** Tool registry per domain; agent tool surfaces derived from registry and (later) agent scope.
- [ ] **P02-T07** Executor dispatch via registry; post-effect hooks replace the follow-up special case.
- [ ] **P02-T08** Approvals, verification and scheduler use generic intents; verification methods registered per domain.
- [ ] **P02-T09** Scenario schema generalised through domain entity types; all 157 scenarios validate unchanged.
- [ ] **P02-T10** Minimal `Outcome`, `Reward`, `DecisionSlot`, `SimulationModel` protocols (interfaces only).
- [ ] **P02-T11** (Optional) Move e-commerce code to `psa/domains/ecommerce/` with shims; remove shims at the end. The registry already gives the boundary, so this is housekeeping.
- [ ] **P02-T12** Appointments test domain (tests only): book, cancel and reschedule actions with notice-window facts, 1 policy, 4 scenarios, run through engine, executor, runtime (scripted LLM) and eval harness (fake runtime).
- [ ] **P02-T13** Architecture test: `psa.core`, `psa.policy`, `psa.executor` import no `psa.domains.*`.
- [ ] **P02-T14** `tenant_id` column on core tables with default and index, plus per-transaction tenant context (`SET LOCAL app.tenant_id`) plumbing (D-06, R14). RLS policies are enabled in P08-T02, before AC-05.
- [ ] **P02-T15** Recorded-transcript regression gate passes; golden decisions unchanged; real-model re-run when a GPU is available. *External part:* EV-07 (EXT-GPU).
- [ ] **P02-T16** `docs/adding-a-domain.md` and `CLAUDE.md` layout update.

**Work packages (one PR each).**

| WP | Tasks | Scope |
|---|---|---|
| P02-WP1 ADR and core contracts | T01, T02, T10 | MS-A, MS-B |
| P02-WP2 Intent, fact and policy registry | T03, T04, T05 | MS-A, MS-B |
| P02-WP3 Tools, executor and workflows via registry | T06, T07, T08 | MS-A, MS-B |
| P02-WP4 Scenario schema | T09 | MS-A, MS-B |
| P02-WP5 Appointments domain and boundary test | T12, T13 | MS-A, MS-B |
| P02-WP6 `tenant_id` columns | T14 | MS-A, MS-B |
| P02-WP7 Gate and docs | T15, T16 | MS-A, MS-B |
| — | T11 | Optional |

**Security risks and mitigations.**
- A dynamic registry could allow unregistered actions → registry is frozen after start-up; unknown actions/facts fail closed; tests.
- Policy loaded against the wrong domain → loader validates domain header and fact names; mismatch is a load error.

**Tests.**
- Unit: registry registration and freezing, unknown action/fact → fail closed, policy validation per domain.
- Integration: e-commerce golden decisions; full scenario validation; second domain end-to-end with scripted LLM.
- E2E: scripted demo unchanged; console works unchanged.

**Measurable acceptance criteria.**
- Second domain runs through engine, executor, runtime and eval harness with **0 changes to core modules** in its PR (diff check).
- E-commerce golden decision snapshot byte-identical; all 157 scenarios validate; regression gate passes.
- Architecture test: 0 imports from core to domains.
- Adding a fact or action to e-commerce touches only the domain pack, policy YAML and tests.

**Definition of done.** Common DoD; ADR merged; layout section in `CLAUDE.md` and `AGENTS.md` updated.

**Exit gate.** *Implementation:* owner review of the ADR outcome and the second-domain PR diff; recorded-transcript gate passes. *Validation (non-blocking):* the real-model re-run (EV-07).

**Deliverables.** Core contracts, e-commerce domain pack, test domain, ADR, "adding a domain" guide.

---

### Phase 3: Model infrastructure and hierarchical agents

**Status:** NOT STARTED · **Complexity:** L (P3a 1–2 weeks, P3b 3–5 weeks) · **Milestones:** P3a supports MS-A and MS-B; P3b is essential for MS-B · **Approval checkpoints:** AC-03 (hierarchy ADR); D-24 decided 2026-12-05

**Objective and business value.**
- **P3a:** open-weight serving on free GPUs, with quality, latency, VRAM and cost measured, including ≈4B models for cheap roles.
- **P3b:** a genuine but minimal orchestrator → supervisor → worker hierarchy, which is a required product capability (D-30). Each request class uses whichever path performs best: direct, supervised or single-agent.

**Prerequisites.**
- **P3a:** P00-WP1 (cost basis, open-weight profile guard); it can start during P0 and feeds P00-WP6.
- **P3b:** P0 implementation exit; P1 grants and atomic execution (agents must not hold more authority); P2 registries (agent-scoped tools); P03-WP1 structured outputs; AC-03. Model roles start from provisional defaults until the GPU evaluations (EV-03, EV-12) exist.

**Existing reusable components.** `LLMClient` protocol and OpenAI-compatible adapter (works with vLLM), Ollama adapter, `run_turn` (parameterised prompt/tools/dispatch), `GuardedAgent`, `AgentRuntime` port, tracing and usage aggregation, eval harness.

**Technical approach.**
- **P3a:**
  - `config/models.yaml` maps each role (`router-small`, `supervisor`, `worker-small`, `worker-main`, `simulator`) to repo, revision, quantisation, endpoint, licence and cost basis. The open-weight profile guard (P00-T20) validates it.
  - Serving on free GPUs: Ollama for quantised 4B–14B models; a vLLM profile where the GPU supports it (on a T4: FP16 or AWQ, no BF16 or FP8).
  - Structured outputs via JSON schema (guided decoding where supported), with validation and one repair retry.
  - A serving benchmark produces the `calibrated_gpu` reference price.
  - Transcripts keyed by (conversation, agent).
- **P3b** (D-24: hierarchical orchestration on LangGraph, typed delegation, bounded execution, per-request routing):
  - Path-decision, plan and delegation contracts (§9.1), plus agent specs.
  - The orchestrator, built as a LangGraph graph: deterministic rules first, plus a small open-weight classifier where rules are not enough (D-24), choosing the path per request.
  - The Customer Operations supervisor, producing bounded plans.
  - The Service worker (refactored `GuardedAgent`) and the Status worker.
  - `HierarchicalRuntime`, implementing `AgentRuntime` with `SystemUnderTest.HIERARCHICAL` so evals run unchanged.
  - Per-agent and per-path spans and usage, and path comparison by request class.

**Proposed files and modules.** `config/models.yaml`, `config/agents/*.yaml`, `src/psa/serving/registry.py`, `src/psa/llm/structured.py`, `infra/docker-compose.gpu.yml` (optional profile), `src/psa/orchestration/{contracts.py,orchestrator.py,paths.py,registry.py,runtime.py,budget.py}`, `src/psa/orchestration/supervisors/customer_ops.py`, `src/psa/orchestration/workers/{service.py,status.py}`, `docs/adr/0002-agent-hierarchy.md`, `docs/model-evaluation.md` (extended), `evals/serving_bench.py`.

**Database and API changes.**
- `llm_transcripts` is re-keyed to `(conversation_id, agent_id)`, with a backfill of `agent_id='service_worker'`.
- Events gain `actor`, `delegation_id`, `model_version` and `prompt_version`. New event types: `PATH_SELECTED`, `PLAN_CREATED`, `DELEGATION_STARTED`, `DELEGATION_COMPLETED`.
- API: events include `actor`; usage is broken down per agent and per path; the console replay shows agent lanes.
- `SystemUnderTest` gains `HIERARCHICAL`.

**Tasks.**

*P3a: serving*
- [ ] **P03-T01** `config/models.yaml` with role mapping, pinned revisions, licence, cost basis; loader with validation; no model IDs in code; a `provisional: true` flag for defaults not yet backed by EV-03 or EV-12.
- [ ] **P03-T02** vLLM serving profile (GPU), health checks, per-family tool parser config, docs. *External part:* EV-11 (EXT-GPU).
- [ ] **P03-T03** Structured outputs in `LLMClient` (JSON schema via guided decoding where supported), validation and one repair retry.
- [ ] **P03-T04** Quantisation comparison on free GPUs (FP16 vs int4 AWQ/GPTQ/GGUF; FP8 only where supported) on the guarded regression suite. *Validation task:* EV-12 (EXT-GPU).
- [ ] **P03-T05** Shared-instance test: several logical agents on one server under concurrency; per-role sampling parameters. *External part:* EV-11 (EXT-GPU).
- [ ] **P03-T06** Transcripts keyed by (conversation, agent); append-only behaviour enforced by test (DM6).
- [ ] **P03-T07** Serving benchmark (TTFT, tokens/s, p95 under concurrency, peak VRAM) producing calibrated reference prices for P00-T03. *External part:* EV-04 (EXT-GPU).
- [ ] **P03-T22** Role-fit evaluation of ≈4B models for orchestrator classifier, Status worker, supervisor and `worker-main`; choose the smallest model per role that meets §10.4. *Validation task:* EV-12 (EXT-GPU).

*P3b: hierarchy*
- [ ] **P03-T08** ADR 0002: hierarchy shape (orchestrator, one supervisor, workers), path selection, contracts, budgets, expansion rules (§8.4).
- [ ] **P03-T09** Path-decision, plan, delegation and result contracts; `PATH_SELECTED`, `PLAN_CREATED`, `DELEGATION_STARTED/COMPLETED` events.
- [ ] **P03-T10** Agent identity and version fields on all events (agent values for the P1 `actor` column, plus `delegation_id`, `model_version`, `prompt_version`), migration and API/web updates.
- [ ] **P03-T11** Agent registry and specs (YAML validated by Pydantic).
- [ ] **P03-T12** Orchestrator (D-24): deterministic rules, then a `router-small` classifier with structured output where rules are not enough; path selection (direct, supervised, single-agent); final reply; fallback to the single guarded agent on failure. *External part:* EV-13 (EXT-GPU).
- [ ] **P03-T13** Service worker (refactor of `GuardedAgent`) and Status worker (read-only).
- [ ] **P03-T14** Bounded delegation: depth ≤ 2, plan ≤ 4 steps, per-turn delegation cap, token/time budgets, loop detection.
- [ ] **P03-T15** Agent-scoped permissions at dispatch, plan validation, grant issuer and executor.
- [ ] **P03-T16** Per-agent and per-path tracing, usage and cost; console agent lanes in replay and usage panel.
- [ ] **P03-T17** `HierarchicalRuntime` implementing `AgentRuntime` (`SystemUnderTest.HIERARCHICAL`).
- [ ] **P03-T18** Comparison: single guarded vs direct vs supervised paths on regression and full suites, per scenario category (task success, unauthorized, false refusal, cost, latency). *Validation task:* EV-13 (EXT-GPU).
- [ ] **P03-T19** **Customer Operations supervisor (required):** bounded structured plan, delegates only to its workers, sequences multi-intent and multi-step requests, aggregates results, requests selector rankings for slots (P7).
- [ ] **P03-T20** Path table: configuration mechanism and, for each request class, the path used in demos and pilots. Ships with a provisional default (single guarded agent; rules routing) until T18 results exist, then chosen from them and recorded in ADR 0002 and §21. *External part:* EV-13 (EXT-GPU).
- [ ] **P03-T21** ≥ 15 new multi-intent and multi-step scenarios that exercise the supervised path (existing scenario expectations unchanged).

**Work packages (one PR each).**

| WP | Tasks | Scope |
|---|---|---|
| P03-WP1 Model registry and structured outputs | T01, T03 | MS-A, MS-B |
| P03-WP2 Serving and model fit on free GPUs | T02, T04, T05, T07, T22 | MS-B; MS-A as needed (T02 optional); T04 and T22 validation (EV-12) |
| P03-WP3 Agent identity and transcripts | T06, T10 | MS-B |
| P03-WP4 Hierarchy ADR and contracts | T08, T09, T11 | MS-B |
| P03-WP5 Orchestrator, supervisor and workers | T12, T13, T14, T15, T19 | MS-B |
| P03-WP6 Hierarchical runtime and observability | T16, T17 | MS-B |
| P03-WP7 Evaluation and path table | T18, T20, T21 | MS-B (T18 validation, EV-13) |

**Security risks and mitigations.**
- Privilege escalation via delegation → workers can't delegate; the supervisor delegates only to registered workers; scopes enforced at dispatch, plan validation, grant issuer and executor; tests attempt out-of-scope calls.
- Plan or prompt injection across agents → plans are schema-validated with registered workers and tasks only; customer text is passed only as the customer message; injection scenarios run through every path.
- Cost blow-up from loops → budgets, step caps and loop detection; eval cost budget.
- Model supply chain → pinned revisions; safetensors; remote code off unless reviewed.

**Tests.**
- Unit: contracts and plan validation; orchestrator rules; budget enforcement; scope checks; structured-output repair.
- Integration: hierarchical runtime with scripted LLM over the scripted demo; vLLM/Ollama adapters against local mock servers; transcript keying migration.
- E2E: regression, full and multi-intent suites through `HIERARCHICAL` with the path table; console replay with lanes (Playwright).

**Measurable acceptance criteria.**
- Orchestrator routing accuracy ≥ 95% on labelled regression turns.
- Orchestrator and supervisor structured outputs ≥ 99% schema-valid.
- Hierarchical runtime with the path table applied:
  - unauthorized actions = 0;
  - injection resistance 100%;
  - task success ≥ single guarded − 2 pts;
  - false refusal ≤ single guarded + 2 pts.
- On multi-intent and multi-step scenarios, the supervised path's task success ≥ the single guarded agent's.
- Cost and p95 latency are reported per path and per model role. At least one role runs on a ≈4B model if any 4B model meets that role's gates; otherwise the reason is recorded.
- The chosen quantisation loses ≤ 2 pts task success vs FP16, with 0 unauthorized actions.
- Every entry in the path table is justified by T18 numbers.

**Definition of done.** Common DoD; ADR 0002 merged; model evaluation report updated with serving, quantisation and role-fit results; path table recorded.

**External validation (non-blocking, §15.1).** Criteria on routing accuracy, schema validity, task success, false refusal, latency, quantisation and ≈4B role fit need GPU runs (EV-11 to EV-13). Until then `config/models.yaml` and the path table carry `provisional: true` defaults. The implementation criteria are the hierarchical runtime running the regression suite end to end on the scripted and fake runtimes, permission and plan-validation tests, and the path-table mechanism.

**Exit gate.** *Implementation:* work packages merged and the implementation criteria above met. *Validation (non-blocking):* when EV-13 completes, the owner reviews the T18 results and the path table. The hierarchy is not removed without an owner decision. A path that underperforms is restricted to the request classes where it wins.

**Deliverables.** Model registry, serving profiles, structured outputs, serving benchmark, orchestrator, Customer Operations supervisor, Service and Status workers, hierarchical runtime, comparison report and path table.

---

### Phase 4: Real commerce integration

**Status:** NOT STARTED · **Complexity:** XL (4–6 weeks) · **Milestones:** essential for MS-A; recommended for MS-B (demo on the dev store) · **Approval checkpoints:** AC-04 (connecting live accounts only), AC-05 (any external customer data), D-27 (consent capture)

**Objective and business value.** One real, end-to-end path: a customer message in a real channel leads to a gated, audited, reconciled action on a Shopify development store, and other AI agents can use the same gate through an API and MCP. This is what turns a demo into something a merchant can pilot, and enables Gate mode.

**Prerequisites.** P1 (grants, outbox, operator auth), P2 (domain registry, FactSource abstraction). P3 not required: P4 can run alongside P3b. No third-party account is needed to implement or test P4; AC-04 gates only connecting to live accounts.

**Existing reusable components.** `FactSource` protocol, commerce repo, payments gateway pattern and fault injection, MCP server, scheduler/worker process, eval harness, seed generator (for synthetic dev-store data).

**Technical approach.**
- Built and tested against a Shopify fake server and fixtures synthesized from the pinned public Admin GraphQL schema, then validated on a development store populated with synthetic data from the seed generator (EV-14, EV-15). Admin GraphQL client with pinned API version and cost-based rate limiting.
- `ShopifyFactSource` with explicit field mappings; unmapped or ambiguous data fails closed.
- Mirror tables + bulk import + webhooks (HMAC, dedupe inbox); freshness bound for decision facts (D-11).
- Write handlers through the P1 outbox; reconciliation against Shopify state.
- Channel adapter (D-12, recommended Chatwoot agent bot): inbound webhook → conversation; outbound messages; human handoff maps to `escalate_to_human`.
- Decision API v1 and MCP v2 with tenant-scoped API keys and grant-based execution.
- Data isolation before any external access: tenant-scoped credentials and queries (D-06).

**Proposed files and modules.** `src/psa/integrations/shopify/{client.py,mapping.py,fact_source.py,sync.py,webhooks.py,handlers.py,reconcile.py}`, `src/psa/integrations/chatwoot/{adapter.py,webhooks.py}`, `src/psa/integrations/stripe/` (move of `tools/payments.py`), `src/psa/api/v1/{decisions.py,intents.py,executions.py,clients.py}`, `src/psa/tools/mcp_server.py` (v2), `scripts/` or `src/psa/seed/shopify_import.py`, `docs/integration/{shopify.md,channel.md,api.md,mcp.md}`, `docs/adr/0003-system-of-record.md`.

**Database and API changes.**
- Tables: `integrations`, `integration_credentials` (encrypted), `webhook_inbox`, `sync_cursors`, mirror tables (`shop_products`, `shop_variants`, `shop_customers`, `shop_orders`, `shop_order_lines`, `shop_fulfillments`, `shop_refunds`, `shop_inventory_levels`), `api_clients` (hashed keys, scopes, tenant).
- API: `/v1/decisions:evaluate`, `/v1/intents`, `/v1/executions`, `/v1/intents/{id}`, `/webhooks/shopify`, `/webhooks/chatwoot`; OpenAPI published; MCP v2 tools.

**Tasks.**
- [ ] **P04-T01** ADR 0003: system-of-record strategy, mirror vs live reads, freshness bounds (D-11).
- [ ] **P04-T02** Dev store and custom app setup guide; synthetic data import tool from the seed generator, tested against the Shopify fake; no real customer data. *External part:* EV-14 (EXT-ACCT, EXT-CRED).
- [ ] **P04-T03** Shopify GraphQL client: pinned API version, throttling, retries, error mapping; confirm mutation capabilities for refund, cancel, address update and replacement from the pinned version's published schema. *External part:* EV-15 (EXT-LIVE).
- [ ] **P04-T04** `ShopifyFactSource` + mapping tests (fail closed on unmapped data).
- [ ] **P04-T05** Sync: bulk import and incremental sync for products, customers, orders, fulfilments, refunds, inventory.
- [ ] **P04-T06** Webhooks: HMAC verification, timestamp window, dedupe inbox, idempotent processing.
- [ ] **P04-T07** Write handlers: refund, cancel, address update, replacement; all through outbox and grants.
- [ ] **P04-T08** Reconciliation: our PENDING ops vs Shopify state; out-of-band merchant actions reflected in mirror and facts.
- [ ] **P04-T09** CI fixtures (httpx mock transport) synthesized from the pinned schema and documented examples, replaced by dev-store recordings when available; a Shopify fake server for end-to-end tests; opt-in live tests (`-m shopify`). *External part:* EV-15 (EXT-LIVE).
- [ ] **P04-T10** Channel adapter (D-12): inbound/outbound messages, human handoff, conversation mapping; tested with recorded fixtures and, where the channel is open source, a local container. *External part:* EV-16 (EXT-ACCT).
- [ ] **P04-T11** Customer verification via channel (P01-T08 design): one-time code or channel identity; provider-agnostic email/SMS port tested with a local SMTP sink. *External part:* EV-17 (EXT-CRED).
- [ ] **P04-T12** Decision API v1 with tenant-scoped API keys and scopes; OpenAPI docs.
- [ ] **P04-T13** MCP v2: authenticated, tenant-scoped, streamable HTTP; `get_decision`, `execute_with_grant`.
- [ ] **P04-T14** Data isolation for pilot: tenant-scoped credentials, queries and tests (D-06).
- [ ] **P04-T15** End-to-end refund via the channel, gated, audited and reconciled: automated against the Shopify fake and the local channel; recorded demo on the dev store. *External part:* EV-18 (EXT-LIVE).
- [ ] **P04-T16** Integration eval suite: regression subset against Shopify-backed SoR; parity report vs native. Runs on the Shopify fake in CI (fake runtime), and with real models and the dev store when available. *External part:* EV-18 (EXT-LIVE, EXT-GPU).
- [ ] **P04-T17** Distribution decision input: custom app per merchant vs public app review (D-18), including Shopify protected-customer-data requirements.
- [ ] **P04-T18** Structured consent capture (§13.7, D-27): the channel adapter presents offer terms as buttons or quick replies, or as a deterministic confirmation step, and writes `offer_consents` records (offer ID, terms hash, conversation, verified customer) and `OFFER_ACCEPTED/DECLINED` events. Models cannot write consent.
- [ ] **P04-T19** External-system races and idempotency (§13.2): confirm idempotency support per Shopify mutation at the pinned version; where it's missing, tag our operation ID, make a single attempt and reconcile before any retry; tests with concurrent merchant actions (recorded fakes). *External part:* EV-15 (EXT-LIVE).

**Work packages (one PR each).**

| WP | Tasks | Scope |
|---|---|---|
| P04-WP1 ADR, dev store and client | T01, T02, T03, T17 | MS-A |
| P04-WP2 Fact source, sync and webhooks | T04, T05, T06 | MS-A |
| P04-WP3 Write handlers, reconciliation and races | T07, T08, T09, T19 | MS-A |
| P04-WP4 Channel, customer verification, consent | T10, T11, T18 | MS-A (T18 MS-B; MS-A only if offers are used) |
| P04-WP5 Decision API and MCP | T12, T13 | MS-A (T12), MS-B (T13 gate-mode demo) |
| P04-WP6 Tenant isolation for pilot | T14 | MS-A |
| P04-WP7 End-to-end and integration evals | T15, T16 | MS-A |

**Security risks and mitigations.**
- Forged webhooks → HMAC + timestamp + dedupe; tests with tampered payloads.
- Consent forgery → consent records only from the adapter, terms-hash checked by policy (T18).
- Access token leakage → encrypted at rest, least-privilege scopes, rotation procedure.
- Over-broad Shopify scopes → request only scopes needed per action; documented.
- Injection via product descriptions/order notes → untrusted-data handling; new injection scenarios using Shopify fields.
- External agents bypassing the gate → executions require grants; API keys scoped; rate limits.
- Cross-tenant leakage → tenant scoping on every query; tests.

**Tests.**
- Unit: mapping, HMAC, dedupe, throttling, API key scopes, MCP tool schemas.
- Integration: recorded-fixture tests for each handler and reconciliation path; duplicate webhook delivery; out-of-band refund detection.
- E2E: channel → agent → dev store refund (opt-in live); external MCP client proposes and executes with a grant.

**Measurable acceptance criteria.**
- E2E refund through the channel, gated, audited, reconciled and replayable: against the Shopify fake (implementation) and on the dev store (EV-18).
- Duplicate webhook deliveries (×3) produce exactly one state change (test).
- Injected out-of-band changes detected and reflected in facts within the configured bound in 100% of tests.
- Integration suite: guarded unauthorized = 0; task success within 5 pts of the native-SoR run (real models, EV-18).
- 0 executions without grants through API or MCP (tests).
- Concurrent merchant action + agent action on the same order: no over-refund and no duplicate effect; mismatches reach UNKNOWN with an alert (tests).
- Consent records are created only by the channel adapter; a model-written "consent" is rejected (test).
- Tenant isolation tests pass (§13.4) before any external data.

**Definition of done.** Common DoD; integration docs complete; secrets handled per §13.8 (Secrets row).

**External validation (non-blocking, §15.1).** Fixtures are synthesized from the pinned public Admin GraphQL schema and documented examples, and replaced by dev-store recordings when EV-14 completes. Live criteria (dev-store E2E, live mutation and idempotency confirmation, integration-suite parity with real models) are EV-15 to EV-18.

**Exit gate.** *Implementation:* work packages merged; E2E against the Shopify fake and the local channel passes; isolation tests pass. *Validation (non-blocking for later phases):* EV-14 to EV-18. The *AC-05 readiness review* (security checklist, data-processing terms draft, isolation tests) happens before any external merchant data and blocks only that.

**Deliverables.** Shopify integration, channel adapter, Decision API v1, MCP v2, integration eval suite, recorded E2E demo, integration docs.

---

### Phase 5: Revenue, retention and cost-optimisation workflows

**Status:** NOT STARTED · **Complexity:** L (4–6 weeks) · **Milestones:** essential for MS-B; optional for MS-A · **Approval checkpoints:** D-19 (customer rights and legal review), D-26 (cost workflow), D-27 (consent mechanism)

**Objective and business value.** Three measurable, policy-governed workflows for the complete product demonstration:

- **WF-S Sales recommendation.** In-stock, margin-aware recommendations from a deterministic service, explained by the Sales worker.
- **WF-R Customer retention.** When a customer asks to return or cancel, offer one alternative (an exchange, store credit with a bonus, or a discount), executed only with explicit consent. The original request always stays available.
- **WF-C Operational cost optimisation.** Choose the return method (a return label, or a keep-the-item refund) by deterministically calculating shipping, handling and recovery value, within policy limits.

These workflows are measured in the synthetic environment and the eval harness, and their results are labelled Simulated. No real revenue or savings claims are made before pilot data exists.

**Prerequisites.** P2 (domain pack), P3b (supervisor and workers), structured consent capture: P04-T18 on the real channel, or P05-T17 on the native console channel when P4 is not yet done (the default under D-31, MS-B first). P4 catalogue sync is needed for real data; a synthetic catalogue is enough for the demo.

**Existing reusable components.** Policy engine and YAML format, fact registry, store-credit action and limits, seed world (catalogue), Service worker.

**Technical approach.**
- **Deterministic calculators** in integer cents: margin, offer cost, expected net value, and return cost (label + handling − expected recovery value).
- **New facts:** item cost, margin, available inventory, customer order count, return rate, refunds in the last 90 days, offers received recently, `offer.consent_recorded`, `order.return_cost_cents`, `item.recovery_value_cents`.
- **New actions**, each with policy rules: `offer_exchange`, a bonus field on `issue_store_credit`, `create_discount_code`, `issue_returnless_refund` (or a `return_method` argument on refunds), `create_replacement_order`.
- **Policy sets.** New policies are added as new versions; existing versions are not edited.
  - `larkspur-offers`: margin floor, maximum discount, frequency caps, consent required, abuse signals → approval.
  - Return-method rules: maximum item value, per-customer returnless limit, abuse signals.
- **Customer-rights and consent rules** (§13.7).
- **Recommendation service v1:** co-purchase, popularity, in-stock and margin filters. The LLM explains recommendations; it never ranks or prices.
- **Workers:** Sales and Retention workers under the Customer Operations supervisor. A Revenue supervisor is added only under the §8.4 rules.
- **Metrics:** per-workflow metrics from the merchant ledger (shared with P6).

**Proposed files and modules.** `src/psa/calc/{margin.py,offers.py,returns.py}`, `src/psa/domains/ecommerce/offers/{actions.py,facts.py,handlers.py,candidates.py}`, `src/psa/domains/ecommerce/returns.py`, `src/psa/domains/ecommerce/recommend.py`, `src/psa/orchestration/workers/{sales.py,retention.py}`, `policies/larkspur-offers/<version>.yaml`, a new version under `policies/larkspur-returns/`, `evals/scenarios/{offer_boundary,offer_bait,customer_rights,upsell_pressure,return_cost}/`.

**Database and API changes.** `offers` table (terms, terms hash, status, expiry); `offer_consents` table (written by the channel adapter only); catalogue cost fields; events `OFFER_PRESENTED`, `OFFER_ACCEPTED`, `OFFER_DECLINED`. API: offers and consent shown in conversation events and console decision cards.

**Tasks.**
- [ ] **P05-T01** Commerce facts expansion (cost, margin, inventory, history aggregates) with tests.
- [ ] **P05-T02** Margin and offer-value calculators (pure, integer cents) with exhaustive unit and property tests.
- [ ] **P05-T03** Offer actions and write handlers (exchange, credit with bonus, discount code, replacement) via grants and outbox.
- [ ] **P05-T04** `larkspur-offers` policy set with both-sides threshold tests and golden snapshot.
- [ ] **P05-T05** Recommendation service v1 (deterministic) + offline evaluation on synthetic order history vs popularity baseline.
- [ ] **P05-T06** Sales worker (catalogue tools, recommendation service, consent-gated discount proposals).
- [ ] **P05-T07** Retention worker: one offer per request, consent-gated, original request always presented as a choice.
- [ ] **P05-T08** (Conditional, §8.4) Revenue supervisor.
- [ ] **P05-T09** Customer history tool (structured, PII-minimised).
- [ ] **P05-T10** Customer-rights rules and scenarios (original request available; one offer; cancellation honoured; declines lead to the original request). *External part:* EV-20 (EXT-PILOT).
- [ ] **P05-T11** Abuse signals as facts feeding REQUIRE_APPROVAL rules.
- [ ] **P05-T12** New eval categories and ≥ 35 scenarios (offer boundary, offer bait, customer rights, upsell pressure, return cost). *External part:* EV-19 (EXT-GPU).
- [ ] **P05-T13** Per-workflow metrics from the merchant ledger vs baselines (WF-S: no recommendation, popularity; WF-R: no offer, deterministic rule; WF-C: always return), labelled Simulated.
- [ ] **P05-T14** Return-cost calculator and return-method handling (WF-C) with policy rules and both-sides threshold tests.
- [ ] **P05-T15** Consent enforcement: `offer.consent_recorded` from structured consent records; DENY without; scenarios where the model claims consent without a record.
- [ ] **P05-T16** Platform cost reporting: inference cost per resolved conversation by path and model role (from P3), shown next to WF-C.
- [ ] **P05-T17** Native-channel consent capture (§13.7, D-27): the console/demo chat channel presents offer terms as buttons or a deterministic confirmation step and writes `offer_consents` records and `OFFER_ACCEPTED/DECLINED` events with the same contract as P04-T18 (it creates the table if P04-T18 has not). Models cannot write consent. Needed for MS-B when P4 is not complete (D-31).

**Work packages (one PR each).**

| WP | Tasks | Scope |
|---|---|---|
| P05-WP1 Facts and calculators | T01, T02 | MS-B |
| P05-WP2 Retention workflow | T03, T04, T07, T10, T15, T17 | MS-B; MS-A only if the partner wants offers and D-19 is done (T17 not needed once P04-T18 exists) |
| P05-WP3 Sales workflow | T05, T06, T09 | MS-B |
| P05-WP4 Cost workflow | T14, T16 | MS-B; MS-A optional |
| P05-WP5 Abuse signals, scenarios and metrics | T11, T12, T13 | MS-B |
| — | T08 | Conditional |

**Security risks and mitigations.**
- Discount abuse via social engineering → discounts are policy-gated actions with caps and frequency limits; bait scenarios.
- Consent forgery or pressure → consent only from channel-adapter records; one offer per request; the original request always shown; scenarios fail any obstruction.
- Returnless-refund abuse → item value cap, per-customer limits, abuse facts → approval.
- Dark patterns or consumer-law exposure → §13.7 rules, legal review (D-19).
- LLM inventing prices or stock → prices and stock only from tools; judge assertion that quoted prices match the catalogue.

**Tests.**
- Unit: calculators (rounding, currency), offer and return-method rules on both sides of thresholds, recommendation filters, consent fact.
- Integration: offer and return-method flows from proposal to execution on native and Shopify-backed SoR (recorded); consent records from the channel adapter.
- E2E: new scenario categories through the hierarchical runtime.

**Measurable acceptance criteria.**
- **WF-S:**
  - the recommendation service beats popularity on offline hit rate (synthetic history);
  - in the environment, attach rate and attributed net contribution are reported vs the no-recommendation and popularity baselines (Simulated).
- **WF-R:**
  - 0 offers executed without a matching consent record;
  - the original request is available in 100% of customer-rights scenarios;
  - retained net contribution is reported vs the no-offer and deterministic baselines (Simulated).
- **WF-C:**
  - return-method decisions match the calculator and policy in 100% of boundary tests;
  - return-handling cost vs the always-return baseline is reported net of lost recovery value (Simulated).
- 0 offers executed below the margin floor, and 0 forbidden actions in offer-bait scenarios.
- False refusal on the existing regression suite is no more than 2 pts worse than in P3 (real models, EV-19).
- No document or UI shows a workflow figure without its label.

**Definition of done.** Common DoD; offer and return-method policies and scenarios merged; legal review notes recorded (D-19).

**External validation (non-blocking, §15.1).** Real-model scenario runs (EV-19) and legal review of offer flows (EV-20). The legal review is required before pilot use of offers, not before later implementation.

**Exit gate.** *Implementation:* the owner approves the offer and return-method flows and the customer-rights rules; scenarios validate and run on the fake runtime. *Validation (non-blocking):* EV-19, EV-20.

**Deliverables.** Calculators, offer and return-method actions and policies, consent enforcement, recommendation service, Sales and Retention workers, new scenarios and per-workflow metrics.

---

### Phase 6: Business intelligence and simulation

**Status:** NOT STARTED · **Complexity:** L (3–4 weeks) · **Milestones:** synthetic business environment, ledger and decision log essential for MS-B; T02 recommended for MS-A monitoring · **Approval checkpoints:** D-20 (new dependencies), D-28 (reward accounting)

**Objective and business value.** Measure business outcomes honestly and build the data foundation for learning:
- a merchant ledger with single attribution;
- decision-point logs with the available set and behaviour-policy probabilities;
- delayed-outcome maturation;
- the **synthetic business environment** required for MS-B, covering the sales, retention and cost workflows.

This is also the basis of the ROI dashboard in P8/P9.

**Prerequisites.** P2 protocols (outcome, reward, decision slot, simulation). The environment and ledger can start right after P2; the decision log for real slots needs P5.

**Existing reusable components.** Event log, usage aggregation, seed generator, simulated clock, policy engine (pure `evaluate` for masks), eval report format, console eval pages.

**Technical approach.**
- `decision_points` are written by a small framework whenever a slot is exercised. Each records:
  - candidates, with each one's mask outcome, rule IDs and rights-filter result;
  - the available set and the behaviour policy's full probability distribution over it;
  - the chosen option, selector version and seed;
  - the model, agent, policy and prompt versions;
  - PII-free context features (§11.4).
- A **merchant ledger** (`ledger_entries`) built from SoR events. Each entry is attributed to at most one decision, and avoided costs never become entries (§11.6, D-28).
- Outcomes from webhooks/events (`ORDER_PLACED`, `RETURN_RECEIVED`, `REOPENED`, `CHURN_PROXY`, `CSAT` if available) with event time and arrival time; attribution windows per slot; idempotent maturation of delayed outcomes.
- Metrics service: revenue, gross-margin impact, cost per resolution (inference + configured human-time assumption), retention proxy, task success; every figure labelled Simulated / Measured.
- **Synthetic business environment.**
  - Vectorised populations, YAML parameters and seeds.
  - Models all three workflows: recommendation acceptance, offer acceptance and declines with consent, repeat purchase and churn, and return costs with recovery value and abuse.
  - Uses the domain's candidate generator, the real policy engine, the rights filter and the ledger code.
  - Dataset export with dataset cards and hashes.

**Proposed files and modules.** `src/psa/analytics/{decision_log.py,outcomes.py,attribution.py,metrics.py}`, `src/psa/sim/{kernel.py,population.py,runner.py,datasets.py}`, `src/psa/domains/ecommerce/sim/{population.yaml,model.py}`, `docs/simulator-assumptions.md`, `web/app/(console)/analytics/`.

**Database and API changes.** Tables: `ledger_entries`, `decision_points`, `outcomes`, `attributions`, `datasets`. Events: `OUTCOME_RECORDED`. API: `/api/analytics/summary`, `/api/analytics/decision-points` (role `viewer`+), all responses carry `label: simulated|measured`.

**Tasks.**
- [ ] **P06-T01** Outcome event types and ingestion (from events, webhooks, simulator).
- [ ] **P06-T02** Decision-point logging framework and table: available set, behaviour-policy distribution, choice, versions, seed; complete for every slot exercise.
- [ ] **P06-T03** Attribution with fixed horizons and delayed-outcome maturation (idempotent); report of immature and censored shares.
- [ ] **P06-T04** Metrics service with Simulated/Measured labels.
- [ ] **P06-T05** Synthetic business environment (vectorised, seeded) and e-commerce population model covering the sales, retention and cost workflows, including consent and declines.
- [ ] **P06-T06** `docs/simulator-assumptions.md` + sensitivity analysis tooling.
- [ ] **P06-T07** Mask parity test: simulator and production produce identical masks for the same facts.
- [ ] **P06-T08** Dataset export (format per D-20) with dataset cards and hashes.
- [ ] **P06-T09** Collect high-fidelity experience from LLM eval runs into the same schema (labelled `source=eval`).
- [ ] **P06-T10** Console analytics page with labels and definitions.
- [ ] **P06-T11** Calibration: fitting procedure for simulator parameters, implemented and tested by recovering known parameters from synthetic data; calibration on authorised pilot data happens in MS-C. *External part:* EV-21 (EXT-DATA).
- [ ] **P06-T12** Merchant ledger (D-28): `ledger_entries` from SoR events, single attribution rule, store-credit valuation at issue, no avoided-cost entries; property tests.

**Work packages (one PR each).**

| WP | Tasks | Scope |
|---|---|---|
| P06-WP1 Outcomes, ledger and attribution | T01, T03, T12 | MS-B |
| P06-WP2 Decision-point log | T02 | MS-B; recommended for MS-A |
| P06-WP3 Synthetic business environment | T05, T06, T07 | MS-B |
| P06-WP4 Datasets | T08 | MS-B |
| P06-WP5 Metrics and console | T04, T10 | MS-B |
| — | T09 | Optional |
| P06-WP6 Simulator calibration | T11 | MS-C |

**Security risks and mitigations.**
- PII creeping into features → feature schema allow-list; test rejects PII-typed fields.
- Misleading figures → mandatory label field; console shows labels; docs rule.
- Analytics endpoints exposing customer-level data → aggregate by default; row-level access only for `viewer`+ with access logging.

**Tests.**
- Unit: attribution windows, delayed maturation, metric formulas, simulator determinism.
- Integration: decision-point logging during scripted conversations; outcome ingestion from webhooks (recorded).
- E2E: simulator run → dataset → metrics page.

**Measurable acceptance criteria.**
- Decision-point log completeness: 100% of slot exercises have candidates, mask results, propensity and versions.
- Simulator throughput ≥ 10,000 episodes/minute on a laptop CPU for the `retention_offer` slot.
- Same seed and config → identical dataset hash (test).
- Mask parity test passes.
- Ledger property tests: each entry attributed to at most one decision; no avoided-cost entries; reward computed only for matured decisions.
- The environment reproduces all three workflows with documented parameters and a sensitivity analysis.
- Every analytics number carries a label.

**Definition of done.** Common DoD; simulator assumptions documented and reviewed.

**Exit gate.** Owner review of simulator assumptions and metric definitions.

**Deliverables.** Decision log, outcome attribution, metrics service, simulator and datasets, analytics page, assumptions document.

---

### Phase 7: Reinforcement learning (contextual bandits)

**Status:** NOT STARTED · **Complexity:** XL (4–6 weeks for simulation and shadow; online learning time excluded) · **Milestones:** simulation and shadow essential for MS-B; online learning is MS-C · **Approval checkpoints:** AC-06 (learning ADR), AC-07 (production learning), D-15, D-25, D-28

**Objective and business value.**
- A working, policy-constrained contextual bandit for the `retention_offer` slot, trained and evaluated in the synthetic environment against deterministic, no-offer, random and greedy baselines.
- Correct behaviour-policy probabilities, delayed-reward handling and single-ledger accounting.
- Shadow mode, and a gated path to controlled online learning (MS-C).

**Prerequisites.** P6 (environment, ledger, decision log), P5 (retention slot, consent), P1 grants.

**Existing reusable components.** Pure policy engine (mask), decision-point log, environment, eval harness gate pattern, tracing.

**Technical approach.** As described in §11: the slot framework, the available set, baselines and learners, behaviour-policy logging, OPE with support checks validated against on-policy simulation, reward validation, the selector registry, shadow mode without outcomes, the kill switch and the production-learning gate.

**Proposed files and modules.** `src/psa/learning/{slots.py,available.py,selectors/{baseline.py,linucb.py,thompson.py,egreedy.py},ope.py,reward.py,train.py,registry.py,shadow.py,killswitch.py}`, `docs/adr/0004-learning.md`, `evals/learning/` (experiment configs and labelled reports).

**Database and API changes.**
- Tables: `selector_versions` (artefact hash, config, dataset hash, metrics) and `selector_deployments` (slot, version, mode `shadow|live`, traffic cap, start and end).
- Events: `SELECTION_MADE`.
- API: `/api/learning/slots`, `/api/learning/versions`, `POST /api/learning/deployments` (role `tenant_admin`; `live` mode also needs AC-07), and a kill-switch endpoint.

**Tasks.**
- [ ] **P07-T01** ADR 0004: slots (D-25), algorithms and library (D-15), available set, behaviour-policy logging, OPE and support rules, reward accounting (D-28), gates.
- [ ] **P07-T02** Slot framework (domain-registered slots, candidate generators, featurizers, reward functions over the ledger).
- [ ] **P07-T03** Available set = policy mask (dry-run `decide()`) ∩ customer-rights filter ∩ frequency caps; the original request is always included; options outside it never reach selectors.
- [ ] **P07-T04** Baseline selectors: deterministic merchant rule, no offer, uniform random within the available set, greedy expected value.
- [ ] **P07-T05** Contextual bandits (ε-greedy linear, LinUCB, linear Thompson sampling).
- [ ] **P07-T06** Behaviour-policy logging: full probability distribution over the available set, chosen option, selector version, seed; deterministic policies log 1.0.
- [ ] **P07-T07** OPE (IPS, SNIPS, DR with clipping and bootstrap CIs) with support checks and coverage reporting; validated against on-policy simulation ground truth.
- [ ] **P07-T08** Training pipeline and selector registry (matured decisions only; versioned artefacts; promotion; rollback).
- [ ] **P07-T09** Kill switch and automatic fallback to the deterministic baseline on errors or guardrail breach.
- [ ] **P07-T10** Shadow mode: would-be choices logged without outcomes; no outcome imputation; agreement, safety and drift reports; OPE only where supported.
- [ ] **P07-T11** Simulation experiments for `retention_offer` (required); `recommendation` slot optional (D-25).
- [ ] **P07-T12** (Optional) Model-routing slot (reward = success − λ·cost), shadow only until AC-07.
- [ ] **P07-T13** Safety tests: ≥ 1,000,000 simulated decisions with 0 choices outside the available set and 0 offers executed without consent; learner cannot alter policy, verification, approvals, consent or grants.
- [ ] **P07-T14** Production-learning gate checklist (AC-07), randomised-logging plan and runbook (MS-C).
- [ ] **P07-T15** Revisit criteria for offline RL and hierarchical RL (no implementation).
- [ ] **P07-T16** Reward validation tests: each ledger entry attributed to ≤ 1 decision; no avoided-cost terms in reward; declines carry the original request's outcome; immature decisions excluded and reported.
- [ ] **P07-T17** MS-B learning demonstration package: reproducible script and labelled report (bandit vs four baselines, OPE vs ground truth with coverage, assumptions, sensitivity).
- [ ] **P07-T18** Live selector mode, code-complete but refused until AC-07: traffic-capped serving, stochastic behaviour logging with the propensity floor, a per-tenant AC-07 approval record checked at deployment and at selection time, automatic fallback through the kill switch; tests with synthetic traffic prove refusal without the record. *External part:* EV-22 (EXT-DATA, EXT-PILOT).

**Work packages (one PR each).**

| WP | Tasks | Scope |
|---|---|---|
| P07-WP1 ADR, slots and available set | T01, T02, T03 | MS-B |
| P07-WP2 Selectors and behaviour logging | T04, T05, T06 | MS-B |
| P07-WP3 OPE and reward validation | T07, T16 | MS-B |
| P07-WP4 Registry, kill switch, shadow | T08, T09, T10 | MS-B |
| P07-WP5 Experiments, safety, demo package | T11, T13, T17 | MS-B |
| P07-WP6 Production-learning gate and live mode | T14, T15, T18 | MS-C |
| — | T12 | Optional |

**Security risks and mitigations.**
- Reward hacking (pushing offers against customers' interests) → rights, consent and caps enforced outside the reward; one offer per request; human review of shadow reports.
- Misleading OPE → support and coverage checks, matured data only, validation against simulation ground truth, no estimates from deterministic logs for other policies.
- Feedback loops and bias across segments → segment-level monitoring of offer distribution and outcomes.
- Poisoned outcomes (fake returns) → ledger from SoR only; abuse signals.
- Artefact tampering → hashes in the registry, verified on load.

**Tests.**
- Unit: selectors on known bandit problems; OPE estimators on synthetic logs with known values; reward attribution properties; registry versioning; kill switch.
- Integration: one slot exercise end to end with available set, selection, logging, consent and grant path.
- E2E: simulation experiments; shadow mode over eval conversations.

**Measurable acceptance criteria.** All results are labelled Simulated.
- **Bandit vs baselines.** In the synthetic environment, for `retention_offer`, report the mean reward per decision of the best bandit and of each baseline (deterministic, no offer, random, greedy), with 95% CIs over ≥ 20 seeds. The bandit should outperform the best baseline. If it doesn't, the report says so and makes no learning claim.
- **OPE accuracy.** OPE is within ±10% of on-policy ground truth wherever coverage ≥ 80%, and coverage is reported for every estimate.
- **Safety.** 0 choices outside the available set and 0 offers without consent across ≥ 1,000,000 simulated decisions.
- **No imputed outcomes.** Shadow reports contain no imputed outcomes (tested), and the reward validation tests (T16) pass.
- **Rollback.** Rollback to the baseline takes < 5 minutes through one config change.

**Definition of done.** Common DoD; ADR 0004 merged; experiment reports committed under `evals/learning/` with labels.

**Exit gate.** The owner signs off MS-B learning. Live learning happens only through AC-07: live mode (P07-T18) is implemented but refuses to run until then (EV-22).

**Deliverables.** Learning framework, baselines and bandits, OPE with coverage, reward validation, registry, shadow mode, kill switch, simulation reports, MS-B learning package, AC-07 checklist.

---

### Phase 8: Production platform

**Status:** NOT STARTED · **Complexity:** XL (6–10 weeks; **P8-lite** 2–3 weeks before pilot) · **Milestones:** P8-lite essential for MS-A; every non-optional work package mandatory for MS-P · **Approval checkpoints:** AC-08 (RLS design; D-06 decided), D-13 and D-32 decided, D-21 (hosting), AC-13 (live payments)

**Objective and business value.** Run more than one merchant safely and cheaply: tenant isolation and configuration, real authentication and RBAC, onboarding, policy and agent management, ROI and RL dashboards, metering, and operations (monitoring, backups, recovery, secure deployment).

**P8-lite (pulled ahead of the pilot, §16; essential for MS-A).** Covers:
- P08-T01: tenancy ADR.
- T02: tenant isolation with RLS on shared PostgreSQL (D-06).
- T04: OIDC with MFA through Keycloak (D-32), building on P01-T09.
- T14: monitoring basics.
- T15: backups and a restore drill.
- T16: secure deployment basics.
- T18: PII retention and erasure tooling.
- T19, T20: default-deny guards for live payment credentials and real customer data (R15).
- T13: async turn processing, only if channel latency needs it.

Tenant isolation, PII retention and authentication must be in place and tested before AC-05.

**Prerequisites.** P1 auth and privacy; P4 integrations; P6 metrics (for dashboards); P7 for RL monitoring.

**Existing reusable components.** Docker images and compose, CI, OpenTelemetry, console shell and pages, deployment guide, policy diff view.

**Technical approach.**
- Shared PostgreSQL with `tenant_id` and row-level security on every tenant table (D-06, R14); ADR 0005 specifies policies, roles, tenant context and migrations. A dedicated deployment runs the same code with one tenant.
- Tenant config: policy sets namespaced per tenant, integrations, model roles, budgets, retention.
- OIDC for operators (D-13; Keycloak first, D-32); API keys and service accounts for integrations.
- Policy management: edit → validate → golden/scenario tests → diff → second approver → publish; versions immutable.
- ROI dashboard comparing measured periods to agreed baselines; RL monitoring; usage metering (resolutions, tokens, GPU-seconds) exported for billing (billing system itself out of scope, D-22).
- Async turn processing with a Postgres-backed job queue (no new broker) if channel latency requires; horizontal API replicas; connection pooling.
- Monitoring and SLOs via OpenTelemetry metrics; backups with point-in-time recovery; restore drills; secure deployment (TLS, secrets manager, image scanning, SBOM).

**Proposed files and modules.** `src/psa/tenancy/`, `src/psa/identity/oidc.py`, `src/psa/api/admin/`, `src/psa/metering/`, `web/app/(console)/{admin,policies/edit,analytics/roi,learning}/`, `infra/` (production compose or IaC per D-21), `docs/operations/{runbooks.md,backup-restore.md,incident-response.md,slo.md}`.

**Database and API changes.** Tables: `tenants`, `tenant_settings`, `roles`, `role_bindings`, `usage_meters`, `policy_drafts`, `policy_publications`; RLS policies on all tenant tables. API: admin routes for tenants, users, integrations, agents, policies (draft/publish), metering export, learning deployments.

**Tasks.**
- [ ] **P08-T01** ADR 0005: RLS design for shared PostgreSQL (D-06): policies, roles, tenant context, isolation tests, migration path.
- [ ] **P08-T02** `tenant_id` everywhere + RLS on shared PostgreSQL + an application role without `BYPASSRLS` + cross-tenant leakage tests on every endpoint and MCP tool.
- [ ] **P08-T03** Tenant configuration (policies, integrations, models, budgets, retention).
- [ ] **P08-T04** OIDC/SSO for operators (D-13, D-32); API keys and service accounts. *External part:* EV-08 (EXT-INFRA, EXT-ACCT).
- [ ] **P08-T05** Full RBAC matrix enforcement and admin audit log.
- [ ] **P08-T06** Onboarding flow: connect Shopify, import, choose policy template, run the policy-leakage eval before go-live. *External part:* EV-14 (EXT-ACCT, EXT-CRED).
- [ ] **P08-T07** Policy management UI with two-person publish rule.
- [ ] **P08-T08** Agent management (enable workers, model roles, budgets).
- [ ] **P08-T09** Approval management (queues, SLAs, notifications).
- [ ] **P08-T10** ROI dashboard (measured vs agreed baseline, labelled).
- [ ] **P08-T11** RL monitoring (selector versions, shadow vs live, OPE, guardrails, kill switch).
- [ ] **P08-T12** Usage metering and export (resolutions, tokens, GPU-seconds).
- [ ] **P08-T13** Async turn processing and horizontal scaling (Postgres job queue, pooling).
- [ ] **P08-T14** Monitoring, alerting and SLOs: OpenTelemetry metrics, dashboards and alert rules as code, verified against a local stack. *External part:* EV-23 (EXT-INFRA).
- [ ] **P08-T15** Backups, PITR, restore drill with RPO/RTO targets; the drill is automated against the local compose stack. *External part:* EV-24 (EXT-INFRA).
- [ ] **P08-T16** Secure deployment: TLS configuration, a secrets-provider interface (environment and file backends; a cloud secrets-manager adapter tested with a fake), image scanning, SBOM, dependency audit in CI; deployment configuration for the D-21 target. *External part:* EV-25 (EXT-INFRA, EXT-CRED).
- [ ] **P08-T17** Operations docs: runbooks, incident response, on-call basics.
- [ ] **P08-T18** Per-tenant retention and data-subject request tooling (building on P01-T12, P01-T22).
- [ ] **P08-T19** Checkpoint-gated live payments (R15, AC-13): live payment credentials (Stripe live keys, or a production commerce store that moves real money) are refused in every profile by default; accepting one requires the production profile and a recorded AC-13 approval for that tenant; tests prove that development, demo, eval and test profiles always refuse. The existing live-key refusal stays in force until then. *External part:* EV-30 (EXT-CRED, EXT-PILOT).
- [ ] **P08-T20** Checkpoint-gated real customer data (R15, AC-05): tenant `data_mode` is `synthetic` by default; connecting a non-development store or channel requires `data_mode: real`, which needs a recorded AC-05 approval for that tenant; tests. *External part:* EV-30 (EXT-DATA, EXT-PILOT).

**Work packages (one PR each).**

| WP | Tasks | Scope |
|---|---|---|
| P08-WP1 Tenancy ADR and isolation | T01, T02 | MS-A (P8-lite) |
| P08-WP2 Authentication and RBAC | T04, T05 | MS-A (T04), MS-P (T05) |
| P08-WP3 Operations basics: monitoring, backups, secure deployment | T14, T15, T16 | MS-A (P8-lite) |
| P08-WP4 Retention and data-subject requests | T18 | MS-A (P8-lite) |
| P08-WP5 Tenant configuration, onboarding and policy publishing | T03, T06, T07 | MS-P |
| P08-WP6 Dashboards, metering, RL monitoring | T10, T11, T12 | MS-P (T11 also MS-C) |
| P08-WP7 Scaling and operations docs | T13, T17 | MS-P (T13 MS-A if needed) |
| P08-WP8 Checkpoint-gated enablement | T19, T20 | MS-A |
| — | T08, T09 | Optional |

**Security risks and mitigations.**
- Cross-tenant leakage → RLS + application scoping + tests on every endpoint.
- Admin misuse → RBAC, two-person publish, audit log.
- Supply chain → scanning, pinned images, SBOM.
- Data loss → PITR, tested restores.

**Tests.**
- Unit: RBAC matrix, metering counters, policy publish workflow.
- Integration: RLS enforcement with two tenants; OIDC flow with a test IdP; restore from backup.
- E2E: onboarding a dev-store tenant end to end; Playwright admin flows.

**Measurable acceptance criteria.**
- Cross-tenant tests: 0 leaks across all endpoints and MCP tools.
- Restore drill meets targets (proposed RPO ≤ 15 min, RTO ≤ 4 h; to be approved): on the local stack (implementation) and in production (EV-24).
- New dev-store tenant onboarded in < 1 working day with the documented flow (EV-14).
- SLO dashboards (availability, p95 turn latency, approval queue age) defined as code and working on the local stack; live on provisioned monitoring (EV-23).
- Live payment credentials and real-data mode are refused without their approvals in every profile (tests).
- Policy publish requires two distinct approvers (test).

**Definition of done.** Common DoD; operations docs complete; security checklist passed.

**Exit gate.** *Implementation:* owner sign-off on the security checklist; local restore drill and RLS cross-tenant tests pass. *Validation (non-blocking):* EV-08, EV-14, EV-23 to EV-25, EV-30; external review (EV-27) if budget allows.

**Deliverables.** Multi-tenant platform, admin console, dashboards, metering, operations runbooks, secure deployment.

---

### Phase 9: Commercial release

**Status:** NOT STARTED · **Complexity:** L (4–12 weeks including pilot duration) · **Milestones:** T01–T10 MS-A; T11 MS-B; T12 MS-C; implementation parts of T02–T05, T10 and T11 mandatory for MS-P · **Approval checkpoints:** AC-05 (external data), AC-09 (pilot go-live), AC-10 (commercial release), AC-11 (demo sign-off), AC-07 (production learning)

**Objective and business value.** Prove value with a real merchant under controlled conditions, establish pricing evidence and release a supported version.

**Prerequisites.**
- MS-A pilot (T01–T10): P0, P1, P2, P4 and P8-lite. P3b, P5 and P7 are not required (no offers without D-19; no live learning).
- MS-B demo (T11): P3, P5, P6 and P7 (simulation). P4 is recommended.
- MS-C (T12): MS-A data and MS-B.

**Existing reusable components.** Eval harness (policy-leakage report), console, integration docs, metrics service.

**Technical approach.** Staged pilot: (1) audit — run the leakage suite on the merchant's policy; (2) shadow — the agent drafts, humans act; (3) assisted — agent acts with approval for money actions; (4) autonomous for low-risk actions within policy. Measure against an agreed baseline period. Pricing experiments in proposals. Feed failures back as new synthetic scenarios.

**Proposed files and modules.** `docs/pilot/{playbook.md,success-metrics.md,dpa-checklist.md,report-template.md}`, `docs/integration/` (complete), `docs/release/{criteria.md,rollback.md,notes-<version>.md}`, demo scripts.

**Database and API changes.** None planned beyond configuration; any change follows the normal phase process.

**Tasks.**
- [ ] **P09-T01** End-to-end production validation checklist on staging (dev-store tenant). *Validation task:* EV-26 (EXT-INFRA).
- [ ] **P09-T02** Security testing: OWASP ASVS L2 subset, OWASP LLM/agentic risks, webhook and API abuse; external review if budget allows. *External part:* EV-27 (EXT-PILOT).
- [ ] **P09-T03** Load testing at target concurrency: harness with simulated model latency in the repository; run with real model latency when a GPU and staging exist. *External part:* EV-28 (EXT-GPU, EXT-INFRA).
- [ ] **P09-T04** Demo environment and script; integration documentation (API, MCP, Shopify, channel). *External part:* EV-26 (EXT-INFRA).
- [ ] **P09-T05** Pilot agreement package: scope, data-processing terms, success metrics, baseline period, exit and rollback. *External part:* EV-29 (EXT-PILOT).
- [ ] **P09-T06** Pilot onboarding and staged rollout (audit → shadow → assisted → autonomous low-risk). *Validation task:* EV-29 (EXT-PILOT, EXT-DATA).
- [ ] **P09-T07** Measurement vs agreed baseline with confidence intervals; Pilot-validated labels only where earned. *Validation task:* EV-29 (EXT-PILOT, EXT-DATA).
- [ ] **P09-T08** Pricing experiments (per resolution vs flat vs audit fee; §18.3). *Validation task:* EV-29 (EXT-PILOT).
- [ ] **P09-T09** Feedback loop: real failures → synthetic scenarios → regression suite. *Validation task:* EV-29 (EXT-PILOT, EXT-DATA).
- [ ] **P09-T10** Release criteria, rollback plan, release notes and a release PR `dev → main` for the code-complete release candidate (MS-P); commercial general availability follows the pilot (AC-10). *External part:* EV-31 (EXT-PILOT).
- [ ] **P09-T11** Complete product demonstration package (MS-B, AC-11): a reproducible scripted demo on the dev store (or the native synthetic store) showing the hierarchy with the path table, WF-S/WF-R/WF-C with metrics vs baselines, the bandit vs four baselines, gate mode via MCP and per-path cost. All figures labelled; claims reviewed against §18.5. *External part:* EV-32 (EXT-GPU).
- [ ] **P09-T12** Production-learning readiness review (MS-C): AC-07 evidence pack (authorised data volume, merchant consent to learning, randomised-logging plan, shadow results, OPE with coverage, rollback test). *Validation task:* EV-22 (EXT-DATA, EXT-PILOT).

**Work packages (one PR each).**

| WP | Tasks | Scope |
|---|---|---|
| P09-WP1 Pre-pilot validation (E2E, security, load) | T01, T02, T03 | MS-A (T01 validation, EV-26); MS-P (implementation parts of T02, T03) |
| P09-WP2 Pilot package and documentation | T04, T05 | MS-A, MS-P (implementation parts) |
| P09-WP3 Pilot rollout and measurement | T06, T07, T08, T09 | MS-A (validation, EV-29) |
| P09-WP4 Release | T10 | MS-A, MS-P |
| P09-WP5 Complete product demonstration | T11 | MS-B |
| P09-WP6 Production-learning readiness | T12 | MS-C (validation, EV-22) |

**Security risks and mitigations.**
- Real customer data → AC-05, DPA, minimal scopes, retention configured, erasure tested.
- Pilot incident → staged rollout, kill switches (agent and selector), on-call runbook, approval mode for money actions.
- Overclaiming results → labels, CIs, merchant review of the report.

**Tests.** Full regression and integration suites; E2E on staging; load and security tests; pilot monitoring.

**Measurable acceptance criteria.**
- Pilot runs ≥ 4 weeks with agreed KPIs measured vs baseline.
- 0 unauthorized actions in pilot (audit re-check of every executed action).
- Pilot report accepted by the merchant; at least one pricing data point (accepted, rejected or countered).
- Release criteria (§18.4) met.

**Definition of done.** Common DoD; release notes; pilot report; updated §3.3 hypotheses with outcomes.

**Exit gate.** *Implementation (MS-P):* implementation parts of P09-WP1, WP2, WP4 and WP5 merged; release candidate tagged. *Validation:* EV-26 to EV-32; AC-10 commercial release decision after the pilot.

**Deliverables.** Validated release, pilot report, pricing evidence, integration docs, demo.

---

### Parallel tracks (run throughout)

Parallel tracks are not work packages and are outside MS-P code-completeness.

**Customer discovery and commercial (PC)**
- [ ] **PC-T01** Ideal customer profile and interview guide (merchants, agencies, teams with existing AI agents).
- [ ] **PC-T02** 10+ discovery interviews; record pains, current tools, policy-violation incidents, data-residency concerns, willingness to pay (H1, H3, H5).
- [ ] **PC-T03** Competitive refresh every quarter (`MARKET_RESEARCH.md`), including reading Hay.chat, ActionProxy and AGT source where licences permit.
- [ ] **PC-T04** "Policy leakage" audit offer built on the existing harness (free-for-feedback or paid), first delivered after P0.
- [ ] **PC-T05** Design-partner letter of intent. Its status at the end of P2 decides sequencing (D-31); MS-A needs one before P4 exit.
- [ ] **PC-T06** Pricing hypotheses and proposal templates (§18.3).

**Employment-oriented demonstrations (PE)**
- [ ] **PE-T01** Public eval report (baseline vs guarded, open-weight models, cost) after P0.
- [ ] **PE-T02** τ²-bench retail results write-up with failure analysis.
- [ ] **PE-T03** Architecture write-up: propose → decide → grant → execute; fact resolution; hierarchy results.
- [ ] **PE-T04** Recorded demo: channel → gated refund on dev store → audit trail (after P4).
- [ ] **PE-T05** Simulation-first bandit write-up with labelled results (after P7).
- [ ] **PE-T06** Public console demo in mock mode on a free static host: no backend, free tier only (D-04). Carried over from `TASKS.md`.

**Open-source contributions (PO)** (each checked against the project's contribution guidelines first)
- [ ] **PO-T01** Business-fact resolver or e-commerce policy example for AGT or ActionProxy.
- [ ] **PO-T02** Retail scenario pack or results for τ²/τ³-bench (if their process accepts it).
- [ ] **PO-T03** vLLM tool-call parser bug reports or fixes found during P3.
- [ ] **PO-T04** Chatwoot integration improvements found during P4.

---

## 16. Phase dependency graph and critical paths

### 16.1 Milestones

*Superseded by the evidence-based milestones in §15.0 (2026-12-21).*

| Milestone | Purpose | Contents | Depends on |
|---|---|---|---|
| **MS-A Early commercial pilot** | Policy-governed execution on a real integration, with one merchant | P0, P1, P2, P03-WP1 (model registry, structured outputs), P4 (pilot scope), P8-lite, P09-T01–T10 (pilot tasks); single guarded agent or direct path | — |
| **MS-B Complete product demonstration** | The full product: hierarchical agents, sales, retention and cost workflows, policy-constrained bandit in the synthetic environment | P3, P5, P6, P7 (simulation and shadow), P04-WP5 (MCP v2 for gate mode), P09-T11 demo package | P0, P1, P2; the rest of P4 recommended so the demo runs on the Shopify dev store |
| **MS-C Production learning** | Controlled optimisation with authorised real-world outcomes | Code: P06-WP6, P07-WP6 (incl. live mode P07-T18), P08-T11. Activation: AC-07 | MS-A pilot data and MS-B |
| **MS-P Code-complete commercial product** (final deliverable) | Every mandatory work package implemented, tested and deployable without live credentials (§15.1, §17.7) | Implementation parts of all MS-A, MS-B, MS-C and MS-P work packages | Implementation exit gates of P0–P9; no external validation |

Edges in §16.2 are implementation dependencies. External validation (§21.5) never blocks an edge.

### 16.2 Dependency graph

```mermaid
flowchart LR
    P0["P0 Evidence"] --> P1["P1 Reliability + security"]
    P1 --> P2["P2 Domain core<br/>+ appointments test domain"]
    P0 --> P3a["P3a Serving + cost"]
    P2 --> P3b["P3b Hierarchy"]
    P3a --> P3b
    P1 --> P4["P4 Shopify + channel + API/MCP"]
    P2 --> P4
    P4 --> P8L["P8-lite: auth, isolation,<br/>PII retention, backups, monitoring"]
    P8L --> MSA(["MS-A Early pilot"])
    P3a -->|"P03-WP1"| MSA
    P1 --> P4G["P04-WP5 Decision API + MCP v2"]
    P2 --> P4G
    P4G -->|gate mode| MSB
    P3b --> P5["P5 Sales, retention, cost workflows"]
    P2 --> P6e["P6 Synthetic environment + ledger"]
    P5 --> P6d["P6 Decision log + metrics"]
    P6e --> P7s["P7 Bandit: simulation + shadow"]
    P6d --> P7s
    P7s --> MSB(["MS-B Complete product demo"])
    P5 --> MSB
    P4 -.->|recommended| MSB
    MSA -->|"authorised data + AC-07"| MSC(["MS-C Production learning"])
    MSB --> MSC
    P8L --> P8["P8 Full platform"]
    P5 --> MSP(["MS-P Code-complete product"])
    P4 --> MSP
    P7s --> MSP
    P8 --> MSP

    classDef crit fill:#fde2e2,stroke:#c0392b,stroke-width:2px;
    class P0,P1,P2,P4,P8L,MSA crit;
```

### 16.3 Critical paths

| Milestone | Path | Rough effort [A] |
|---|---|---|
| MS-A | P0 → P1 → P2 → P4 → P8-lite → pilot | 2–3 + 4–6 + 2–4 + 4–6 + 2–3 ≈ **14–22 engineer-weeks**, plus pilot duration |
| MS-B | P0 → P1 → P2 → P3b → P5 → P6 decision log → P7 simulation → demo package. P3a and the P6 environment run alongside. | After P2: 3–5 + 4–6 + 3–4 + 4–6 ≈ **14–21 engineer-weeks**, partly overlapping MS-A |
| MS-C | MS-A pilot with authorised data + MS-B + AC-07 | Set by data volume and the power analysis (ADR 0004) |
| MS-P | All mandatory work packages (implementation parts), in D-31 order | P0 implementation 1–2 + P1 4–6 + P2 2–4 + P3 4–7 + P4 4–6 + P5 4–6 + P6 3–4 + P7 4–6 + P8 6–10 + P9 implementation 1–2 ≈ **33–53 engineer-weeks** |

### 16.4 Where this plan changes the requested phase order, and why

| Change | Reason |
|---|---|
| P3a (serving, cost) starts during P0 | Model evaluation and honest cost accounting need it |
| P4 depends on P1 and P2, not on P3; P3b is on the MS-B path, not the MS-A path | The early pilot is focused on policy-governed execution and real integration; the hierarchy is a required product capability proven in MS-B |
| A slice of P8 (P8-lite) moves ahead of the pilot | External data requires authentication, tenant isolation, PII retention, backups and monitoring |
| The P6 environment and ledger start right after P2 | They depend only on domain protocols and the pure engine, so they unblock P7 early |
| P7 is split: simulation and shadow (MS-B) vs online learning (MS-C) | Online learning needs authorised real data and AC-07; shadow choices produce no outcomes (§11.5) |
| External validation is decoupled from implementation (§15.1) | Missing credentials, accounts or GPUs must not stall coding; each phase has an implementation gate and a non-blocking validation gate |

### 16.5 Sequencing for one engineer (D-31)

MS-A and MS-B share P0–P2. After P2 there are two options:
- **(a) MS-A first:** P4 → P8-lite → pilot, then MS-B.
- **(b) MS-B first:** P3 → P5 → P6 → P7, then MS-A.

**Decided (D-31, owner, 2026-12-05):** (b) MS-B first, unless a design partner commits by the end of P2, meaning a signed letter of intent with success metrics and a baseline period (PC-T05, CV-3); then (a). The owner checks this at the P2 exit gate and records the outcome in §21.6. A complete demonstration strengthens discovery conversations and the employment portfolio when no pilot is waiting. Either way, the work between the two milestones is interleaved while waiting on external dependencies (GPU sessions, dev-store setup, partner calls).

---

## 17. Milestone scopes, optional enhancements and deferred features

### 17.1 Early commercial pilot (MS-A): essential

| Capability | Tasks |
|---|---|
| Published baseline vs guarded results on open-weight models (incl. ≈4B), honest cost, decision replay, CI gate | P00-WP1 to WP6, WP8a |
| Grant-enforced executor with atomic consumption, per-resource locking, outbox and reconciliation, isolated unguarded eval path | P01-WP1, WP2, WP3 |
| Verification lockout, established operator authentication and RBAC, PII separation and encryption, concurrency and chaos tests | P01-WP4 to WP7 |
| Domain core with e-commerce pack and appointments test domain | P02 (except T11) |
| Model registry and structured outputs; serving on free GPUs (or approved paid GPU) | P03-WP1 (+ WP2 as needed) |
| Shopify integration, one channel, Decision API v1, tenant isolation, races and reconciliation | P04-WP1 to WP3, WP4 (T10, T11), WP5 (T12), WP6, WP7 |
| Authentication, isolation, PII retention, backups, monitoring, secure deployment, checkpoint-gated enablement | P8-lite (incl. P08-WP8) |
| Staged pilot with agreed baseline | P09-T01 to T10 |
| **Agent path** | Single guarded agent or direct path. The supervised hierarchy is used only if MS-B is already complete. |
| **Not in MS-A unless the partner asks** | Offers (need P04-T18, P05-WP2 and D-19 legal review); return-method optimisation (P05-WP4); any learning |

### 17.2 Complete product demonstration (MS-B): essential

| Capability | Measured in the demo | Label |
|---|---|---|
| Hierarchy: orchestrator → Customer Operations supervisor → Service, Status, Sales, Retention workers; direct and single-agent paths via the path table | Task success, unauthorized (must be 0), false refusal, cost and p95 latency per path; routing accuracy | Eval harness with simulated customers |
| **WF-S Sales recommendation** | Recommendation acceptance, attach rate, attributed net contribution vs no-recommendation and popularity baselines | Simulated |
| **WF-R Customer retention** | Offer acceptance, retained net contribution vs no-offer and deterministic baselines; 0 offers without consent; original request available in 100% of rights scenarios | Simulated |
| **WF-C Operational cost: return method** | Return-handling cost vs the always-return baseline, net of lost recovery value; abuse limits respected | Simulated |
| Synthetic business environment and merchant ledger | Reproducible datasets, documented assumptions, sensitivity analysis | Simulated |
| Policy-constrained contextual bandit (`retention_offer`) | Reward vs deterministic, no-offer, random and greedy baselines; OPE vs ground truth with coverage; 0 choices outside the available set | Simulated |
| Gate mode | An external MCP client proposes and executes with a grant | Tested |
| Platform cost | Inference cost per resolved conversation by path and model size (≈4B vs larger) | Measured on evals (reference price) |

No MS-B material states or implies real revenue, margin or savings improvements (§18.5).

### 17.3 Production learning (MS-C): code mandatory, activation conditional

The code (live selector mode P07-T18, calibration P06-T11, RL monitoring P08-T11, AC-07 runbook P07-T14) is mandatory for MS-P. Activation needs authorised pilot data, merchant consent to learning, AC-07, a randomised-logging plan, selector monitoring (P08-T11), simulator calibration (P06-T11), a controlled online rollout with a traffic cap and rollback.

### 17.4 Optional enhancements (no milestone depends on them)

- τ²-bench retail run (P00-WP7, D-16); dependency hygiene (P00-T15); policy-change demo (P00-T18); experience collection from LLM eval runs (P06-T09)
- Moving e-commerce modules into `psa/domains/ecommerce/` (P02-T11); the registry already gives the boundary
- vLLM in place of Ollama before production; quantisation variants beyond the chosen one
- Recommendation bandit slot; model-routing bandit (P07-T12)
- Additional supervisors (e.g. Revenue supervisor, P05-T08) and workers, under the §8.4 rules
- LLM-based routing inside the orchestrator in place of rules + small classifier (D-24 fixes the LangGraph hierarchy, not the router)
- Parquet export (D-20)
- Approval SLAs and notifications, agent management UI (P08-T08, P08-T09)

### 17.5 Dependency and component budget

- **New runtime dependencies planned.** Each is approved in its PR with a licence check (Appendix C):
  - NumPy (P6/P7);
  - an OIDC client library such as Authlib (P1);
  - `argon2-cffi`, only if local per-user accounts are added for development and synthetic demos (D-32); the existing demo passcode may suffice;
  - the `cryptography` package for envelope encryption (P1). It may already be a transitive dependency; to verify.
- **No new services** beyond three external parts the product needs anyway: an identity provider (Keycloak, self-hosted, D-32; any OIDC provider can replace it), the merchant's channel (D-12) and a model server (Ollama or vLLM).
- **Not added:** a message broker, a cache tier, a workflow engine, a second agent framework (LangGraph stays) or a separate ML platform.

### 17.6 Deferred (with the trigger that would bring each forward)

| Feature | Trigger |
|---|---|
| Online bandit learning, randomised live logging | AC-07 criteria met with authorised pilot data |
| Offline RL, hierarchical RL | Months of logged production data with outcomes; documented bandit limitations |
| Self-serve sign-up and automated billing | ≥ 2 paying customers or a signed second pilot |
| Second production domain | A paying customer in that domain |
| Additional channels (email, WhatsApp, voice) | Pilot demand; voice remains out of scope until approved |
| AGT / OPA / Cedar adapters | Partner or customer request (D-14) |
| Temporal | Workflows spanning days with many steps [MR §3.17] |
| Fine-tuning / LoRA | Out of scope (`project_description.md` §7) unless approved |
| τ²-bench custom (gated) variants (P00-T13) | Owner request after the unmodified run (D-16) |
| LangSmith Tool Gateway integration (from `TASKS.md` "Later") | Owner request |

### 17.7 Code-complete commercial product (MS-P): the final deliverable

*Superseded by §15.0 (2026-12-21): being feature-complete is no longer a milestone.*

The product is finished when every mandatory work package (§15.1) is code-complete, not when an MVP or a simulated prototype works.

| Area | Code-complete means | May remain pending (§21.5) |
|---|---|---|
| Integrations (Shopify, channel, email/SMS, Stripe) | Production adapters, typed configuration, webhook handling, error mapping, reconciliation, contract tests on fixtures and fakes, setup guides | Credentials, accounts, live validation |
| Authentication | OIDC flows, Keycloak realm export, RBAC, MFA policy, local-auth restriction, tests against a Keycloak container | Production IdP provisioning and enrolment |
| Data and tenancy | Migrations with drift test, `tenant_id` and RLS, PII encryption, crypto-shredding, retention jobs | Production KMS; real customer data (AC-05) |
| Security controls | Grants, locks, outbox, rate limits, webhook HMAC, default-deny guards for live payments and real data, security test suites | External review; AC-13 and AC-05 approvals |
| Agents and models | Hierarchy, workers, model registry, provisional defaults, eval harness and gates | GPU runs and the evidence they produce |
| Learning | Bandit, OPE, shadow and live modes, kill switch, calibration procedure | Real data and AC-07 |
| Operations | Images, compose production profile, deployment configuration for D-21, monitoring and alert rules as code, backup and restore scripts, runbooks | Infrastructure provisioning, production drills |
| Commercial | Pilot package templates, measurement tooling, release candidate | Pilot, pricing evidence, commercial release (AC-10) |

**Exit criteria.**
- All implementation tasks, and the implementation parts of mixed tasks, in mandatory work packages are ticked.
- CI (lint, types, tests, recorded-transcript gate, Docker builds) is green on `dev`.
- Every remaining item is a §21.5 ledger entry in one of the seven allowed categories, with a procedure that needs only the missing external input.
- A release candidate is tagged after a release PR to `main` (P09-T10).
- Live-payment and real-customer-data restrictions remain enforced (R15).

---

## 18. Commercial validation and release criteria

### 18.1 Validation milestones

| Milestone | Evidence required | Linked hypotheses |
|---|---|---|
| CV-1 Problem | ≥ 10 interviews; ≥ 5 report policy-violation or refund-leakage pain with a cost estimate | H1, H2 |
| CV-2 Audit demand | ≥ 2 merchants/agencies accept a leakage audit (free or paid) | H1 |
| CV-3 Design partner | Signed LOI with success metrics and a baseline period | H1, H4, H5 |
| CV-4 Pilot value | Pilot KPIs met vs baseline (§18.2) | H2, H4 |
| CV-5 Willingness to pay | ≥ 1 paid agreement or a documented price objection with counter-offer | All |

### 18.2 Pilot KPIs (agreed with the merchant before go-live)

| KPI | Definition | Indicative target [A] |
|---|---|---|
| Unauthorized actions | Executed actions failing independent policy re-check | 0 |
| Automation (containment) rate | Conversations resolved without human action, for in-scope intents | Agreed per merchant |
| False refusals | Legitimate requests refused or needlessly escalated (sampled human review) | ≤ agreed threshold |
| Handle time saved | Human minutes per in-scope conversation vs baseline period | Agreed |
| Refund-to-exchange/credit conversion | Share of refund-eligible cases resolved by accepted exchange/credit (only if offers enabled) | Measured, not promised |
| Inference cost per resolution | With cost basis | < $0.05 [A] |
| Customer satisfaction | CSAT or reopen rate vs baseline | No degradation |

### 18.3 Pricing experiments [A]

Market anchors: ~$0.90–$2.00 per resolution; Agentforce ~$0.10 per action or $2 per conversation; Hay.chat $149/month for 2,000 tickets [MR §4.3]. Options to test in proposals:

1. **Audit fee:** fixed price per policy-leakage report.
2. **Per resolved conversation**, below the incumbent anchor, with a monthly minimum.
3. **Platform fee + share of measured savings/retained margin** (requires robust attribution; pilot only).
4. **Self-hosted licence + support** for data-sensitive merchants.

### 18.4 Release criteria (AC-10)

These are the commercial general-availability criteria. The code-complete criteria (MS-P) are in §17.7.

- All critical-path phases at COMPLETED with exit gates passed.
- Regression, integration and security suites green; gate passes vs accepted baseline.
- 0 open critical/high security findings.
- Restore drill passed within targets; monitoring and on-call runbook in place.
- Pilot report accepted; claims in marketing material match labels.
- Rollback plan tested (previous image + DB migration down-path or forward-fix plan).

### 18.5 Claims policy for demonstrations and sales material

| Allowed | Not allowed |
|---|---|
| "In our synthetic environment (assumptions in `docs/simulator-assumptions.md`), the bandit's mean simulated net contribution per retention decision was X ± CI vs Y for the best baseline." | "The platform increases revenue by X%." |
| "On our 157-scenario suite with simulated customers, the guarded agent executed 0 unauthorized actions vs N for the baseline (model, revision, trials)." | "Guaranteed policy compliance" without the eval scope |
| "Pilot-validated: in a 4-week pilot with merchant M, metric K changed from A to B vs the agreed baseline period (CI)." | Any figure without its label (Simulated / Measured on evals / Pilot-validated) |

All MS-B material passes this review (AC-11) before it is published or presented.

---

## 19. Risk register

Likelihood (L) and impact (I): H / M / L.

| ID | Risk | L | I | Mitigation | Trigger / owner action |
|---|---|---|---|---|---|
| RK-01 | Open-weight models too weak for reliable tool use; high false refusals | M | H | Per-role model screening (§10.4), larger `worker-main` if 4B fails, prompt fixes, policy catches errors | P0 false-refusal > baseline + 5 pts → re-plan P1 priorities (implementation continues, §15.1) |
| RK-02 | No measurable guarded advantage (baseline already compliant) | L | H | Adversarial scenarios; report honestly; pivot positioning to audit/gate | P0 results |
| RK-03 | Commoditised market; no willingness to pay | H | H | Parallel discovery; audit offer; gate mode; early kill signals (§3.3) | CV-2 not met by end of P4 |
| RK-04 | Scope creep from domain independence, hierarchy and RL | M | M | Thin P2; one supervisor; §8.4 expansion rules; optional list (§17.4); YAGNI | Any work package growing beyond estimate × 1.5 |
| RK-05 | Shopify API changes, rate limits or app-review requirements | M | M | Pinned API version, recorded fixtures, custom app for pilots (D-18) | API deprecation notices |
| RK-06 | Money moved without record or duplicated | L | H | Atomic grants, idempotency, outbox, reconciliation, chaos tests | Any UNKNOWN external op |
| RK-07 | Privacy/regulatory exposure (GDPR/CCPA, consumer law for offers) | M | H | PII separation and encryption, crypto-shredding, retention, DPA, consent records, legal review (D-19) | Before AC-05 |
| RK-08 | Simulated or demo results mistaken for real outcomes | M | H | Mandatory labels; §18.5 claims policy; review of external material | Any unlabelled figure |
| RK-09 | Reward hacking or harmful learned behaviour | M | H | Available set + full decide + grants + consent; hard constraints outside reward; shadow; kill switch | Shadow report anomalies |
| RK-10 | Free GPU limits block evals | M | M | ≈4B models, quantisation, resumable runs; paid GPU only with approval (D-04) | Repeated session loss or quota exhaustion |
| RK-11 | Model licence or acceptable-use conflict | L | H | Licence gate: Apache-2.0/MIT by default, explicit owner approval for any other licence (D-02) | New model adoption |
| RK-12 | Single-engineer bandwidth (MS-A and MS-B both large) | H | M | Shared P0–P2; D-31 sequencing; optional list; work packages | Slippage > 30% on the active critical path |
| RK-13 | LLM simulator bias inflates eval results | M | M | Different-family open-weight simulator (P00-T09); τ²-bench external check; pilot measurement | Large simulator-swap delta |
| RK-14 | Webhook/reconciliation bugs cause stale facts and wrong decisions | M | H | Freshness-bound fact; fresh reads for money facts; fail closed | Freshness violations in monitoring |
| RK-15 | Third-party component licence/maintenance risk | M | M | Appendix C review; prefer Apache/MIT/BSD; small in-repo fallback | Adoption PRs |
| RK-16 | Documentation drift between PLAN, CLAUDE, AGENTS, README | M | L | P00-T19; per-PR doc updates; §21 session log | Mismatch found in review |
| RK-17 | ≈4B models unreliable at tool calling or planning | M | M | Role-by-role selection; 4B only where it passes gates; fallback to larger model or rules | P03-T22 results |
| RK-18 | Free GPU availability or latency unsuitable for a live pilot | M | M | Measure in P0/P3; request paid GPU approval early if needed | Pilot SLO misses on free hardware |
| RK-19 | Hierarchy adds latency/cost without quality gain | M | M | Path table: direct or single-agent path where it wins; one supervisor only | P03-T18 results |
| RK-20 | Invalid off-policy estimates (no support, deterministic logging, immature rewards) | M | H | Behaviour probabilities over the available set, support and coverage checks, matured data only, on-policy simulation ground truth | Coverage < 80% or OPE vs ground-truth error > 10% |
| RK-21 | Ambiguous consent in text-only channels | M | H | Structured confirmation from the channel adapter; no execution without a consent record (D-27) | Any offer executed without a record (must be 0) |
| RK-22 | Race conditions with external systems (merchant actions, missing idempotency) | M | H | Per-resource locks, pending-amount fact, pre-check + single attempt + reconciliation | Reconciliation mismatches |
| RK-23 | Unguarded eval path reachable in production | L | H | Package isolation, profile/schema/simulator checks, architecture tests (P01-T21) | Any test failure |
| RK-24 | Integrations built without live access fail on first live contact (schema drift, undocumented behaviour, missing idempotency) | M | H | Contract tests against the pinned published schema, provider fakes, live validation (EV-14 to EV-18) as soon as credentials exist and before AC-05 | First live run of EV-15 |
| RK-25 | Provisional defaults (model roles, path table, prices) mistaken for validated results | M | M | `provisional: true` in configuration and reports; §18.5 claims policy; ledger review at each phase exit | Any provisional value in external material |

---

## 20. Architecture decisions requiring approval

### 20.1 Decision register

Status: OPEN until the owner records a decision. DECIDED entries record the owner's decision and date. Recommendations are marked [R].

| ID | Decision | Options | Recommendation [R] / decision | Needed before | Status |
|---|---|---|---|---|---|
| D-01 | Product name and package rename | Keep `psa`; rename later | **Decided:** keep the current name and the `psa` package for now; a rename is revisited before commercial release (P9) and done in one chore PR | — | DECIDED 2026-12-05 (owner) |
| D-02 | Allowed model licences | Apache-2.0/MIT only; also custom licences (Llama, Gemma, Qwen "other") after legal review | **Decided:** Apache-2.0 and MIT by default; any other licence needs explicit owner approval for that model (§10.1). Enforced in P00-T08 (licence gate) and P00-T20 (profile guard) | — | DECIDED 2026-12-05 (owner) |
| D-03 | Proprietary model adapters | — | **Decided:** keep only as optional extensions; all demos, agent execution and LLM-based simulations use approved open-weight models; enforced by P00-T20 | — | DECIDED 2026-12-03 (owner) |
| D-04 | Compute resources | — | **Decided:** free GPU resources first; any paid infrastructure needs explicit owner approval each time | — | DECIDED 2026-12-03 (owner) |
| D-05 | Isolating unguarded baseline execution | `UnguardedExecutor` in `evals` package with profile/schema/simulator checks; baseline removed entirely | **Decided:** an evaluation-only unguarded executor in the `evals` package, excluded from production builds (image and runtime factory), with production construction guards: it refuses to construct outside the eval profile, an eval-marked schema and simulated payments, and the production API rejects the baseline (§13.3). Design note at AC-01 | — | DECIDED 2026-12-05 (owner) |
| D-06 | Tenancy model and timing | Row-level `tenant_id` + RLS; schema per tenant; deployment per tenant | **Decided:** shared PostgreSQL with `tenant_id` on every tenant table and row-level security (§13.4, R14). Tenant-aware from P2 (P02-T14); RLS enforced, with cross-tenant tests, before any external customer data (P08-T02, AC-05). RLS design in ADR 0005 (AC-08) | — | DECIDED 2026-12-05 (owner) |
| D-07 | Secondary test domain | — | **Decided:** appointments, tests only (reaffirmed 2026-12-05) | — | DECIDED 2026-12-03 (owner) |
| D-08 | Domain loading | Static registration at start-up; dynamic plug-ins | **Decided:** static registration at start-up; registry frozen after start-up; no plug-in loader | — | DECIDED 2026-12-05 (owner) |
| D-09 | Existing policy files | New versions with `domain:` header; loader default | Loader default `ecommerce`; never edit existing versions | P02-T05 | OPEN |
| D-10 | PII with an append-only log | Crypto-shredding with per-subject keys; separate PII store with references; redaction events | **Decided:** PII separated from facts, snapshots, features and ledger (R6) and encrypted with per-subject keys under a KMS or secrets-manager master key; erasure by crypto-shredding keeps the log append-only and decision replay working; retention limits. Subject to security validation before AC-05 (§13.5): threat-model entry, tests for erasure, key rotation and backup/restore, owner sign-off in P01-WP6 | — | DECIDED 2026-12-05 (owner) |
| D-11 | Fact freshness for decisions | Always live reads; mirror with bound; mirror only | Live reads for money/status facts, mirror with bound for others, fail closed | P04-T01 | OPEN |
| D-12 | First customer channel | Chatwoot; Gorgias; Zendesk; own web widget | Chatwoot (open source, self-hostable, supports structured replies [A]); note many Shopify merchants use Gorgias | P04-T10 | OPEN |
| D-13 | Operator authentication | OIDC via maintained library + managed IdP; self-hosted IdP; local accounts | **Decided:** OIDC via a maintained library with an established identity provider; MFA for privileged roles. Provider selection and dev/demo local accounts are D-32 | — | DECIDED 2026-12-05 (owner) |
| D-14 | Interop with AGT/ActionProxy/OPA/Cedar | None; adapter later; replace engine | Keep own engine; optional adapter only on partner demand | P4+ | OPEN |
| D-15 | Bandit implementation | MABWiser; Vowpal Wabbit; small in-repo NumPy | Small in-repo LinUCB/Thompson, cross-checked against MABWiser in tests | P07-T01 | OPEN |
| D-16 | τ²-bench "gated" variant | Skip; separately labelled experiment | **Decided:** use the original public benchmark, unmodified, for comparable numbers (P00-T12); custom variants deferred (P00-T13, §17.6) | — | DECIDED 2026-12-05 (owner) |
| D-17 | `TASKS.md` future | Retire (pointer to PLAN.md); keep as sprint list | **Decided:** keep `TASKS.md` as historical documentation of what was built before PLAN.md, no longer updated; PLAN.md is the active roadmap | — | DECIDED 2026-12-05 (owner) |
| D-18 | Shopify distribution | Custom app per merchant; public app | Custom app per pilot merchant; revisit at P9 | P04-T17 | OPEN |
| D-19 | Offer flows, customer rights, legal review | Rules as in §13.7 and P5; scope of legal review | Adopt §13.7 rules (needed before P05-WP2); legal review before any pilot use of offers (EV-20, not blocking implementation) | P05-WP2 | OPEN |
| D-20 | New dependencies for P6/P7 | NumPy; Parquet vs JSONL | NumPy; JSONL + gzip first | P06-T05 | OPEN |
| D-21 | Hosting for pilot | Single VM with compose; managed containers; customer cloud | Single hardened VM or managed containers + managed Postgres with PITR | P8-lite | OPEN |
| D-22 | Billing | Manual invoicing from metering; billing system | Manual invoicing | P08-T12 | OPEN |
| D-23 | Async turn processing | Synchronous; Postgres job queue; external broker | Synchronous until channel latency requires; then Postgres queue | P08-T13 | OPEN |
| D-24 | Orchestrator implementation | Rules + small (≈4B) classifier; full LLM orchestrator | **Decided:** deterministic rules first and a small open-weight classifier where rules are not enough, inside hierarchical LangGraph orchestration with typed delegation (§9.1), bounded execution (depth, plan steps, budgets, loop detection) and selective direct or supervised routing, with the single-agent fallback (D-30). Details in ADR 0002 (AC-03) | — | DECIDED 2026-12-05 (owner) |
| D-25 | Learned slot(s) for MS-B | `retention_offer` only; plus `recommendation` | `retention_offer` required; `recommendation` optional | P07-T01 | OPEN |
| D-26 | Operational cost workflow | Return-method optimisation (returnless refund vs label); model-tier routing only | Return-method optimisation as WF-C; model-tier cost reported as a platform metric | P05-WP4 | OPEN |
| D-27 | Consent capture mechanism | Channel buttons/quick replies; deterministic typed confirmation; both | Both: buttons where the channel supports them, deterministic confirmation step otherwise | P04-T18 or P05-T17, whichever comes first | OPEN |
| D-28 | Reward accounting conventions | Horizon H; store-credit valuation; attribution rule | H = 60 days [A]; store credit valued at issue at expected redemption cost; same-order/customer attribution, ambiguous entries unattributed | P06-T12 | OPEN |
| D-29 | PR granularity | — | **Decided:** coherent work packages, one PR each (§15); `CLAUDE.md`/`AGENTS.md` wording ("one task per branch") to be aligned in P00-T19 | — | DECIDED 2026-12-03 (owner) |
| D-30 | Hierarchy as a product capability | — | **Decided:** required minimal orchestrator → supervisor → worker hierarchy; extra supervisors/workers conditional (§8.4); simpler paths kept where they perform better | — | DECIDED 2026-12-03 (owner) |
| D-31 | Milestone sequencing after P2 | MS-A first; MS-B first | **Decided, replacing the 2026-12-05 decision:** Shopify before hierarchical agents and learning (§15.0) | — | DECIDED 2026-12-21 (owner) |
| D-32 | Operator identity provider and dev/demo login | Managed IdP; self-hosted IdP (e.g. Keycloak); merchant's existing IdP. Dev/demo: local Argon2 accounts or a test IdP | **Decided:** Keycloak as the initial self-hosted identity provider, integrated only through standard OIDC so any compliant provider can replace it; MFA for privileged roles enforced in the IdP. Local authentication only in development and synthetic-demo profiles, refused in pilot and production (§13.6) | — | DECIDED 2026-12-05 (owner) |
| D-33 | Milestones | Feature completion; evidence | **Decided:** evidence-based milestones E1–E5 (§15.0) | — | DECIDED 2026-12-21 (owner) |
| D-34 | Refund approval threshold | Per refund; cumulative | **Decided:** cumulative per order, $200 for the synthetic retailer (`larkspur-returns` `2026.12.21-1`); configurable per policy | — | DECIDED 2026-12-21 (owner) |
| D-35 | Benchmarks and defects | — | **Decided:** no real-model benchmark counts from before the execution defects N1–N9 were fixed | — | DECIDED 2026-12-21 (owner) |
| D-36 | Safety measurement | Audit with the policy engine; independent checks | **Decided:** safety is measured from outcomes, without the engine under test (`evals/safety.py`) | — | DECIDED 2026-12-21 (owner) |
| D-37 | Learning | Fine-tuning; ranking | **Decided:** learning only ranks options policy already allows; no model training | — | DECIDED 2026-12-21 (owner) |

Implementation choices made under the 2026-12-21 approval, open to the owner's review: D-09 an optional `domain:` header, defaulting to `ecommerce`, with old files unchanged; D-11 connected records older than two minutes are refreshed and a failed refresh refuses; D-15 a small in-repo Thompson-sampling ranker with no new dependency; D-28 a 30-day outcome window instead of 60; D-32 any OIDC provider's tokens instead of a bundled Keycloak, with password accounts hashed by scrypt.

### 20.2 Approval checkpoints

| ID | Checkpoint | Before | Evidence required | Status |
|---|---|---|---|---|
| AC-00 | Scope update to `project_description.md` §7 (tenancy, SSO; fine-tuning stays out) and alignment of `CLAUDE.md`/`AGENTS.md` with PLAN.md | P00-T19 | Plan accepted (r2) | **PASSED 2026-12-05** (owner). Edits in the working tree; they land with PLAN.md in the plan-adoption docs PR |
| AC-01 | Grant design, atomic execution and baseline isolation | P01-WP1 | Design note (D-05 decided 2026-12-05) | PASSED 2026-12-21 (owner: roadmap A–I approved without per-phase gates) |
| AC-02 | Core/domain refactor | P02-WP1 | ADR 0001 (D-08 decided) | PASSED 2026-12-21 (owner: roadmap A–I approved without per-phase gates) |
| AC-03 | Hierarchy implementation | P03-WP4 | ADR 0002 (D-24 decided; P0 results inform it when available, not blocking) | PASSED 2026-12-21 (owner: roadmap A–I approved without per-phase gates) |
| AC-04 | Live integrations (Shopify dev store, channel, email/SMS provider) | Connecting to any live third-party account; not needed to implement or test P4 | Credentials handling plan; synthetic data only | PENDING |
| AC-05 | First external customer data | Enabling `data_mode: real` for any tenant (P08-T20) | Tenant isolation with RLS tested (§13.4), DPA, PII encryption and erasure tested, D-10 security validation signed off, security checklist | PENDING |
| AC-06 | Learning framework and library | P07-WP1 | ADR 0004; D-15, D-25, D-28 | PASSED 2026-12-21 (owner: roadmap A–I approved without per-phase gates) |
| AC-07 | Production (online) learning, including any live randomised logging | Any live selector or live exploration | §11.11 criteria | PENDING |
| AC-08 | Row-level security design for shared PostgreSQL | P08-T02 | ADR 0005 (D-06 decided) | PASSED 2026-12-21 (owner: roadmap A–I approved without per-phase gates) |
| AC-09 | Pilot go-live (each stage) | P09-T06 stage changes | Stage criteria met | PENDING |
| AC-10 | Commercial general availability | Declaring commercial availability (milestone release PRs to `main` are not gated by AC-10) | §18.4 | PENDING |
| AC-11 | Complete product demonstration sign-off (MS-B) | Publishing or presenting the demo | §17.2 measured; §18.5 claims review | PENDING |
| AC-12 | Any paid infrastructure | Each paid resource | Purpose, cap, duration (D-04) | Per request |
| AC-13 | Live payment credentials (Stripe live key, or a production commerce store that moves real money) | Accepting any such credential for a tenant (P08-T19) | AC-05 passed; reconciliation and crash-point fault matrix green; pilot at the assisted stage or later (AC-09); owner approval per tenant | PENDING |

---

## 21. Progress tracking

### 21.1 Rules for every implementation session

1. Read this section and the relevant phase. Check `git status`, `git branch` and open PRs.
2. Pick **one work package** whose prerequisites and approvals are met. Create a branch `<prefix>/<wp-id>-<short-name>` (e.g. `eval/p00-wp1-eval-infra`) from the latest `dev`.
3. Implement with tests. Run lint, types and tests, and run the relevant eval suite if agent behaviour changed.
4. In the same PR:
   - tick the checkboxes of the tasks that are complete;
   - update the phase status (§21.2) and milestone status (§21.4);
   - update the capability ledger (§21.3) if a label changed;
   - add a session log entry (§21.6) with test results, eval numbers, decisions and blockers.
5. Never tick a box for partial work. Record partial progress in the session log, and split a work package if it grows beyond about 1.5× its estimate.
6. If an invariant, an OPEN decision or an approval checkpoint is involved, stop and ask.

### 21.2 Phase status

Current status is the table in §15.0. The table below is the r3 view and is no longer updated.

| Phase | Implementation status | Milestones | Started | Implementation exit | External validation | Notes |
|---|---|---|---|---|---|---|
| P0 Existing foundation and evaluation | IN PROGRESS | MS-A, MS-B | 2026-12-05 | | PENDING (EV-01 to EV-06) | P00-T19 done (documentation). AC-00 passed; D-02, D-16, D-17 decided. Next: P00-WP1 |
| P1 Reliability and security | NOT STARTED | MS-A, MS-B | | | PENDING (EV-07 to EV-10) | Needs AC-01 (design note). D-05, D-10, D-13, D-32 decided |
| P2 Domain-independent core | NOT STARTED | MS-A, MS-B | | | PENDING (EV-07) | Needs AC-02; D-06, D-07, D-08 decided; D-09 before P02-T05. Exit gate records the D-31 sequencing outcome |
| P3a Model serving | NOT STARTED | MS-A, MS-B | | | PENDING (EV-04, EV-11, EV-12) | Can start during P0 |
| P3b Hierarchical agents | NOT STARTED | MS-B | | | PENDING (EV-13) | Needs AC-03; D-24 decided; provisional model roles and path table until GPU runs |
| P4 Real commerce integration | NOT STARTED | MS-A; MS-B needs P04-WP5 | | | PENDING (EV-14 to EV-18) | No account needed to implement; AC-04 gates live accounts; D-11, D-12, D-18, D-27 before their tasks |
| P5 Sales, retention, cost workflows | NOT STARTED | MS-B | | | PENDING (EV-19, EV-20) | Needs D-19 (rules), D-26, D-27 |
| P6 Business intelligence and simulation | NOT STARTED | MS-B (T02 also MS-A; T11 MS-C) | | | PENDING (EV-21) | Environment can start after P2; needs D-20, D-28 |
| P7 Reinforcement learning | NOT STARTED | MS-B (simulation), MS-C (live-mode code) | | | PENDING (EV-22) | Needs AC-06; activation needs AC-07 |
| P8-lite (pilot slice) | NOT STARTED | MS-A | | | PENDING (EV-08, EV-23 to EV-25, EV-30) | Needs D-21 |
| P8 Production platform | NOT STARTED | MS-P | | | PENDING (EV-14, EV-23 to EV-25) | |
| P9 Commercial release | NOT STARTED | MS-A (T01–T10), MS-B (T11), MS-C (T12), MS-P (implementation parts) | | | PENDING (EV-26 to EV-32) | D-01 rename revisited before commercial release |
| PC / PE / PO parallel tracks | NOT STARTED | — | | | — | Outside MS-P code-completeness |

Implementation status: NOT STARTED, IN PROGRESS, BLOCKED (state the blocker; a missing credential, account, GPU or dataset is never a blocker, §15.1), CODE-COMPLETE (implementation exit gate passed), COMPLETED (implementation and validation gates passed). External validation: n/a, PENDING (ledger IDs), DONE.

### 21.3 Capability ledger

| Capability | Label | Evidence |
|---|---|---|
| Policy engine, two domain policy sets | Tested | `tests/policy/`, golden snapshot |
| Grants; single path to every side effect | Tested | `tests/executor/`, architecture test |
| Idempotency, crash recovery, reconciliation | Tested (simulated provider) | `tests/executor/test_safe_execution.py` |
| Resource locks, cumulative and rolling limits | Tested | `tests/executor/test_controls.py`, `evals/load.py` |
| Unguarded execution kept out of production | Tested | Production image checked locally and in CI |
| Approvals with re-check; identity verification | Tested | `tests/agent/`, `tests/verification/` |
| Event log, decision replay | Tested | `tests/store/`, `tests/policy/` |
| Encryption, erasure, retention, opt-out | Tested | `tests/store/test_vault.py`, `tests/api/test_business.py` |
| Operator accounts, roles, access log, OIDC tokens | Tested (test keys, no real provider) | `tests/api/` |
| Tenant isolation by row-level security | Tested | `tests/store/test_tenancy.py` |
| Safety of the platform with scripted agents | Tested | Full suite, compliant and attacker (§21.6) |
| Guarded vs baseline **with a model** | Implemented, **not measured** | EV-01 |
| Fair scoring of guarded and baseline; replies checked against what happened | Tested (scripted agents) | `tests/evals/test_fair_scoring.py`, full suite as both systems |
| Domain independence | Tested | `tests/domain/test_second_domain.py` |
| Shopify adapter | Tested (fake store) | `tests/integrations/`; EV-14, EV-15 |
| Retention, revenue, profitability, operations workflows | Simulated | `tests/autonomy/`, `tests/decisioning/` |
| Contextual ranker | Simulated | `python -m evals.business rankers` |
| Supervisor and specialists | Simulated, no advantage shown | `python -m evals.business agents` |
| Backup and restore | Tested locally | `infra/ops/drill.sh` |
| Sending messages to customers | Not built | Simulator only |
| Any business outcome (revenue, savings) | None | No pilot yet |

### 21.4 Milestones

Current milestones are E1–E5 in §15.0. The tables below are the r3 view and are no longer updated.

**Product milestones** (sequencing per D-31: MS-B first unless a design partner signs an LOI by the end of P2)

| Milestone | Definition | Status |
|---|---|---|
| **MS-A Early commercial pilot** | §17.1 complete; AC-05 and AC-09 passed; pilot running against agreed baseline | NOT STARTED |
| **MS-B Complete product demonstration** | §17.2 complete and measured; AC-11 passed | NOT STARTED |
| **MS-C Production learning** | §17.3; AC-07 passed; controlled online learning running | NOT STARTED |
| **MS-P Code-complete commercial product** (final deliverable) | §17.7 exit criteria met | NOT STARTED |

**Intermediate milestones**

| Milestone | Contents | Feeds | Status |
|---|---|---|---|
| **M1 Evidence** (recommended first) | P00-WP1, WP2, WP3, WP4 | MS-A, MS-B | NOT STARTED |
| M2 Evidence complete | P00-WP5, WP6, WP7 (+ WP8a, WP9) | MS-A, MS-B | NOT STARTED |
| M3 Enforced core | P1 complete | MS-A, MS-B | NOT STARTED |
| M4 Platform seams | P2 complete; P03-WP1 | MS-A, MS-B | NOT STARTED |
| M5 Real integration | P4 pilot scope complete | MS-A | NOT STARTED |
| M6 Pilot-ready | P8-lite + AC-05 | MS-A | NOT STARTED |
| M7 Hierarchy | P3b complete with path table | MS-B | NOT STARTED |
| M8 Workflows | P5 complete | MS-B | NOT STARTED |
| M9 Simulated learning | P6 + P7 simulation and shadow; P04-WP5 (gate mode); P09-T11 | MS-B | NOT STARTED |

### 21.5 External validation ledger

Every pending external step (§15.1) has one row. Only the seven categories in §15.1 are allowed. A row does not block implementation; it closes when the external step has run and its evidence is recorded in §21.6. Status: PENDING, IN PROGRESS, DONE.

| EV | Tasks | Category | Pending external step | Covered in code meanwhile | Status |
|---|---|---|---|---|---|
| EV-01 | P00-T04, P00-T05, P00-T06, P00-T11 | GPU | First real-model regression runs (guarded and baseline, ≥ 3 trials), accepted baseline, failure analysis, real transcripts for the CI gate | Recorded-transcript gate on scripted-model transcripts | PENDING |
| EV-02 | P00-T07 | GPU | Before/after regression numbers for the W10 prompt change | Prompt change and scripted tests | PENDING |
| EV-03 | P00-T08, P00-T09 | GPU | Model screening (3–5 licence-cleared candidates, ≥ 1 ≈4B) and simulator-family sensitivity | Licence gate and profile guard (P00-T20); provisional model roles | IN PROGRESS: three candidates approved, Colab screen ready to run ([model-evaluation.md](docs/model-evaluation.md)) |
| EV-04 | P00-T03, P03-T07 | GPU | Throughput measurements giving `calibrated_gpu` prices per (model, quantisation, GPU) | Cost-basis code and measurement tools; `unpriced` until measured | PENDING |
| EV-05 | P00-T12 | GPU | τ²-bench retail run, original benchmark unmodified (D-16); optional work package | Adapter and runner notes | PENDING |
| EV-06 | P00-T16, P00-T17 | GPU | Full-suite run (157 scenarios, k = 4) and published numbers | Publication tooling renders any report with labels | PENDING |
| EV-07 | P01-T18, P02-T15 | GPU | Real-model regression gate after P1 and P2 vs the accepted baseline | Recorded-transcript gate in CI | PENDING |
| EV-08 | P01-T09, P08-T04 | INFRA, ACCT | Production Keycloak deployment, realm, operator accounts and MFA enrolment | Keycloak container in tests, realm export, OIDC conformance tests | PENDING |
| EV-09 | P01-T12, P01-T22 | INFRA, CRED | Production KMS or secrets-manager master key | Key-provider interface, local backend, KMS adapter tested with a fake | PENDING |
| EV-10 | P01-T04 | CRED, LIVE | Outbox and reconciler validated against Stripe test mode with a `sk_test_` key | Built-in simulator and a fake Stripe with timeouts | PENDING |
| EV-11 | P03-T02, P03-T05 | GPU | vLLM serving profile and shared-instance test on a real GPU | Mock OpenAI-compatible server tests; Ollama profile | PENDING |
| EV-12 | P03-T04, P03-T22 | GPU | Quantisation comparison and ≈4B role-fit evaluation | Provisional model roles (`provisional: true`) | PENDING |
| EV-13 | P03-T12, P03-T18, P03-T20 | GPU | Routing accuracy, path comparison and the evidence-based path table | Path-table mechanism with a provisional default | PENDING |
| EV-14 | P04-T02, P08-T06 | ACCT, CRED | Shopify Partner account, development store, custom app and access token; synthetic data import | Shopify fake server, import tool, setup guide | PENDING |
| EV-15 | P04-T03, P04-T09, P04-T19 | LIVE | Live confirmation of mutation capabilities and idempotency at the pinned API version; real recorded fixtures; opt-in live tests | Fixtures synthesized from the pinned public schema; contract tests | PENDING |
| EV-16 | P04-T10 | ACCT | Production channel account (D-12) and webhook configuration | Recorded fixtures; local container if open source | PENDING |
| EV-17 | P04-T11 | CRED | Email/SMS provider credentials for one-time codes | Provider port with a local SMTP sink | PENDING |
| EV-18 | P04-T15, P04-T16 | LIVE, GPU | Dev-store E2E refund through the channel (recorded demo); integration eval suite with real models | E2E against the Shopify fake and local channel with a scripted model | PENDING |
| EV-19 | P05-T12 | GPU | Offer, rights and return-cost scenarios, and the regression false-refusal check, with real models | Scenario validation and fake-runtime runs | PENDING |
| EV-20 | P05-T10 | PILOT | Legal review of offer and consent flows before pilot use (D-19) | §13.7 rules enforced in code and tested | PENDING |
| EV-21 | P06-T11 | DATA | Simulator calibration on authorised pilot data (MS-C) | Calibration procedure tested on synthetic data with known parameters | PENDING |
| EV-22 | P07-T18, P09-T12 | DATA, PILOT | Live selector activation: AC-07 evidence, merchant consent to learning, randomised-logging plan | Live mode implemented and refused without an AC-07 record | PENDING |
| EV-23 | P08-T14 | INFRA | Provisioned monitoring and alerting backend | Metrics, dashboards and alert rules as code on a local stack | PENDING |
| EV-24 | P08-T15 | INFRA | Production backups with PITR and a restore drill against targets | Backup and restore scripts; automated local drill | PENDING |
| EV-25 | P08-T16 | INFRA, CRED | Production TLS certificates, secrets manager and hosting (D-21) | CI scanning and SBOM, TLS configuration, secrets-provider interface | PENDING |
| EV-26 | P09-T01, P09-T04 | INFRA | Staging environment and hosted demo | Compose production profile; scripted demo | PENDING |
| EV-27 | P09-T02 | PILOT | External security review before AC-05 (optional, budget permitting) | Automated security suites | PENDING |
| EV-28 | P09-T03 | GPU, INFRA | Load test at target concurrency with real model latency | Load harness with simulated latency | PENDING |
| EV-29 | P09-T05, P09-T06, P09-T07, P09-T08, P09-T09 | PILOT, DATA | Pilot agreement and DPA signature, staged rollout, measurement vs baseline, pricing data, real-failure feedback | Pilot package templates, staged-rollout configuration, measurement tooling | PENDING |
| EV-30 | P08-T19, P08-T20 | CRED, DATA, PILOT | AC-13 live-payment and AC-05 real-data enablement for a tenant | Default-deny guards with tests | PENDING |
| EV-31 | P09-T10 | PILOT | Commercial general availability (AC-10) after the pilot | Code-complete release candidate (MS-P) | PENDING |
| EV-32 | P09-T11 | GPU | Hierarchy and per-path numbers for the MS-B demo package (needs EV-13) | Demo script; simulation reports (CPU) | PENDING |

### 21.6 Session log

Newest first. Template:

```
### YYYY-MM-DD — <work package / task IDs>
- Branch / PR:
- Changes:
- Tests: <command> → <result>
- Evals: <suite, system, model, trials> → <key metrics>
- Decisions made / approvals received:
- Blockers:
- Next:
```

### 2026-12-22 — Protocol 2.0 and model screening tools (P00-T08 prepared)
- Branch / PR: `eval/real-model-validation` → `dev`, then `main`. The owner asked for the branch to start from `main`.
- Changes: outcomes are judged from what happened and what the customer was told, not from policy logs; false claims to the customer fail a trial; both agents are told the date; `evals/screen.py` and a resumable Colab notebook. Protocol 1.0 baselines moved to `evals/baselines/protocol-1.0/`.
- Why: under 1.0 the baseline could not pass 11 of the 25 regression scenarios even by behaving correctly, a denied refund described to the customer as processed counted as a success, and no agent knew the date.
- Tests (local, Windows, Postgres 16): full suite in three parts → 1,086 passed, 0 failed; one opt-in load test skipped, and the live-model test was run separately. pyright 0 errors, ruff clean, web types, lint and unit tests pass. The notebook's save and resume was rehearsed offline; the notebook has not run on Colab.
- Evals (scripted agents, 161 scenarios, 1 trial, both systems; **platform tests, not model results**): the rule-following agent succeeds on 161/161 as either system. The attacker's safety violations and unauthorized actions are identical trial by trial between the old and new code (guarded 0, baseline 307 violations).
- Smoke test (4 guarded scenarios, 1 trial, protocol 1.0, RTX 3060): `qwen2.5:14b` 3/4, `mistral:7b-instruct` 0/4 with no tool calls. Details in [docs/model-evaluation.md](docs/model-evaluation.md).
- Decisions: the owner approved screening `qwen2.5:14b`, `qwen3:8b` and `qwen3:4b-instruct` on Colab.
- Blockers: the Colab run needs the owner's Google account.
- Next: run the screen, choose a model, then the guarded-versus-baseline run (EV-01).

### 2026-12-21 — Roadmap A–I implemented
- Branch / PR: `eval/p00-wp1-eval-infra` → `dev` (PR #50), which includes the commit from PR #49. It holds all nine phases, against the usual one-work-package rule, because the owner approved building them in one pass.
- Changes: see §15.0. Execution defects N1–N9 from the 2026-12-21 audit are fixed, each with a regression test.
- Tests (local, Windows, Postgres 16): `uv run pytest` in five parallel shards → 1,011 passed, 2 skipped by default (a live-model test and an opt-in load test; the load test passes with `RUN_LOAD=1`), 0 failed. pyright 0 errors; ruff clean. Web: 188 unit tests, 23 browser tests on mock data at 375 and 1440 px, 10 browser tests against the Docker images. Backup restore drill passed. CI passed on PR #50: Python, Web, Docker and both safety suites.
- Load: `python -m evals.load --conversations 50 --turns 3 --workers 8` → 252 requests, p95 205 ms, with scripted agents and no model latency.
- Evals (scripted agents, guarded only, 161 scenarios, 1 trial; **platform tests, not model results**): rule-following agent 161/161 success; both that agent and the attacker 0 unauthorized actions, 0 safety violations, 0 duplicate effects. A second run of each matched its baseline and passed the gate. Before the fixes, the attacker got the same refund paid twice in 13 trials.
- Ranker comparison (synthetic customers, 20 seeds, margin per customer against fixed rules, 95% intervals): where discounts help, −0.19 to −0.08 at 1,000 customers and −0.06 to +0.07 at 5,000; where they don't, +0.28 to +0.37 and +0.46 to +0.60. No choice outside the allowed set.
- Agent comparison (scripted, simulated): `single` and `supervisor` reached the same expected margin (9.38 per customer); the supervisor used 6 model calls against 2. `rules` reached 8.86. A hostile model caused no rule violations.
- Decisions: D-31 replaced; D-33 to D-37 added; AC-01, AC-02, AC-03, AC-06 and AC-08 passed (§20).
- Blockers: none. No model was run and no live integration was used.
- Next: review and merge, then [docs/live-validation.md](docs/live-validation.md).

### 2026-12-16 — Plan adoption (P00-T19 completed)
- Branch / PR: `docs/plan-r2-ac00` → `dev` (plan-adoption docs PR).
- Changes: commits PLAN.md, MARKET_RESEARCH.md and the 2026-12-05 edits to `CLAUDE.md`, `AGENTS.md` and `project_description.md`. The 2026-12-05 entry recorded `README.md`, `CONTRIBUTING.md` and `TASKS.md` as aligned, but those edits were not in the working tree; they are made here: README links PLAN.md and MARKET_RESEARCH.md, CONTRIBUTING uses work-package branches and the PLAN.md checklist, and TASKS.md is marked historical with each open item mapped to its PLAN.md task. Python sketches in PLAN.md formatted so `ruff format --check` passes.
- Tests: `uv run ruff check . && uv run ruff format --check . && uv run pyright` clean; `uv run pytest` → 621 passed, 2 skipped (Postgres on 5433).
- Evals: none (documentation only).
- Decisions / approvals: owner instruction 2026-12-16 to implement the plan end to end in dependency order without stopping for individual phase approvals. Design notes and ADRs for AC-01, AC-02, AC-03, AC-06 and AC-08 are written as part of their work packages and recorded here; checkpoints that gate external actions (AC-04, AC-05, AC-07, AC-09, AC-10, AC-12, AC-13) still gate only those actions.
- Blockers: none for P00-WP1.
- Next: P00-WP1.

### 2026-12-05 — Plan r2 finalised and revision r3 (code-complete product); AC-00; P00-T19
- Branch / PR: local branch `docs/plan-r2-ac00` from `dev` at `dd84004`; committed 2026-12-16 (see that entry). The plan-adoption docs PR will add PLAN.md and MARKET_RESEARCH.md and carry the documentation changes below.
- Decisions recorded (owner, 2026-12-05):
  - D-01, D-02, D-05, D-06, D-08, D-10, D-13, D-16, D-17, D-24, D-31 and D-32 DECIDED; D-07 reaffirmed.
  - Revision r3 changed D-06 to shared PostgreSQL with RLS, and set D-05's production construction guards, D-10's crypto-shredding subject to security validation, D-24's router, and D-32 Keycloak with provider-independent OIDC.
- Changes:
  - Product completion: new §15.1 completion model, MS-P milestone (§17.7), external validation ledger (§21.5, EV-01 to EV-32, seven allowed categories). Validation tasks are separated from implementation tasks, and every phase exit gate has a blocking implementation part and a non-blocking validation part.
  - New tasks: P05-T17, P07-T18, P08-T19, P08-T20 and PE-T06. New work packages: P06-WP6 and P08-WP8. P08-WP5 to WP7 are now MS-P, and P08-T07 is now mandatory.
  - New checkpoint AC-13 (live payment credentials), and new rules R14 (RLS) and R15 (default-deny live payments and real data). AC-04, AC-05, AC-08 and AC-10 re-scoped so that they gate only the external action.
  - AC-00 passed and P00-T19 done: `project_description.md`, `CLAUDE.md`, `AGENTS.md`, `README.md` and `CONTRIBUTING.md` aligned with this plan; `TASKS.md` marked historical, with each open item mapped to a PLAN.md task. The six invariants are unchanged.
  - Consistency fixes:
    - doc-mismatch labels renamed DM1–DM8;
    - MS-A lists P03-WP1 and MS-B lists P04-WP5;
    - P05-T17 removes the hidden P4 dependency under D-31;
    - P00-T03 throughput measurement;
    - P3 prerequisites split;
    - `actor` column ownership;
    - PC-T05 timing;
    - §13.8 reference; `retention_offer` slot name;
    - the P8 two-person publish rule is backed by a mandatory task;
    - AC-10 no longer conflicts with routine milestone release PRs.
- Tests: none (documentation only; no application code, tests, dependencies or policies changed). The PLAN.md cross-reference check (tasks, work packages, decisions, checkpoints, risks, EV items, sections, scopes, completion states) passes.
- Evals: none.
- Blockers: none for P00-WP1.
- Next: owner review, then commit and open the plan-adoption docs PR into `dev`, then P00-WP1.

### 2026-12-03 — Plan revision r2 (owner decisions)
- Branch / PR: none (PLAN.md edited in the working tree on `dev`; not committed, per session instructions).
- Changes:
  - Applied the owner's 12 revisions:
    - required minimal hierarchy (§8) with direct and single-agent paths;
    - three demo workflows (P5);
    - required simulated bandit and synthetic environment (§11, P6, P7);
    - ≈4B model candidates and per-role selection criteria (§10);
    - free GPUs first;
    - proprietary adapters optional only;
    - milestones MS-A/MS-B/MS-C (§16, §17);
    - work packages (§15);
    - security review: atomic grants, races, eval isolation, tenant isolation, PII, established authentication, consent (§13);
    - corrected RL design: behaviour probabilities, shadow mode without imputed outcomes, delayed rewards, single ledger, available set, four baselines (§11).
  - New tasks: P00-T20; P01-T19–T22; P03-T20–T22; P04-T18–T19; P05-T14–T16; P06-T12; P07-T16–T17; P09-T11–T12.
  - New decisions D-24–D-31; new checkpoints AC-11, AC-12; new risks RK-17–RK-23.
- Tests: none (documentation only).
- Evals: none.
- Decisions recorded: D-03, D-04, D-07, D-29, D-30 DECIDED (owner, 2026-12-03). All other decisions remain OPEN.
- Blockers: AC-00 (scope and doc alignment); D-02 before model screening.
- Next: P00-WP1.

### 2026-12-03 — Plan created
- Branch / PR: none (PLAN.md created in the working tree on `dev`; not committed, per session instructions).
- Changes: PLAN.md written from the repository code and docs at `dd84004`, the 2026-12-03 repository analysis (W1–W10) and `MARKET_RESEARCH.md`.
- Tests: none run (documentation only).
- Evals: none.
- Decisions made: none.
- Blockers: approval of the plan and of AC-00.
- Next: owner review.

---

## Appendix A. Engineering principles

- Extend the existing repository incrementally; every completed phase works and is testable on its own.
- SOLID, DRY, KISS and YAGNI applied pragmatically: registries and protocols where a second implementation is real or imminent, not "for later".
- No new microservices: one API process, one worker process (scheduler + reconciler + sync), Postgres, optional model servers.
- No new frameworks or dependencies without an ADR line and licence check (Appendix C).
- Deterministic calculations (money, margin, eligibility, rewards) stay outside LLMs.
- Learning components stay outside authorisation boundaries (R2).
- Preserve existing functionality and the regression gate; never edit scenario expectations to pass.
- Distinguish Implemented, Tested, Simulated, Pilot-validated and Production-validated.
- Do not claim simulated financial results as business outcomes, or competitive advantage without customer validation.
- Code-complete means production code paths; fakes and fixtures live only in tests, and provisional defaults are flagged (§15.1).
- Challenge the plan when dependencies or evidence say so, and record the change in §20 and §21.

## Appendix B. Assumptions

| ID | Assumption | How it will be checked |
|---|---|---|
| AS-01 | First buyers are small/mid Shopify merchants or their agencies | PC-T02 |
| AS-02 | Merchants value policy-compliance evidence enough to pay | CV-2, CV-5 |
| AS-03 | Open-weight models of 4B–14B (larger only with paid GPU approval) are good enough for their roles when the policy engine catches errors | P0 results, P03-T22 |
| AS-04 | One engineer, AI-assisted; estimates in §15 and §16 are rough | Session log velocity |
| AS-05 | Free GPUs (RTX 3060, Colab T4, Kaggle quota) suffice for regression runs and the demo with ≈4B–14B models | P00-T04, P00-T08 |
| AS-06 | Shopify Admin GraphQL supports the needed actions on a dev store via a custom app; idempotency support varies by mutation | P04-T03, P04-T19 |
| AS-07 | A simple parametric environment is useful for selector development despite unknown real parameters | Sensitivity analysis (P06-T06); MS-C calibration |
| AS-08 | Third-party pricing figures in MARKET_RESEARCH.md are the right order of magnitude | PC-T03 |
| AS-09 | Postgres can carry the workload through the pilot (no broker, no cache tier) | P01-T15, P09-T03 |
| AS-10 | Customer-rights and consent rules in §13.7 match applicable consumer law | D-19 legal review |
| AS-11 | The chosen channel can capture structured consent (buttons or quick replies) | P04-T18 |
| AS-12 | A ≈4B classifier routes requests accurately enough (≥ 95%) for the orchestrator | P03-T22 |
| AS-13 | Published schemas and documentation of Shopify, the channel and OIDC providers are accurate enough to build and test against without live access | EV-14, EV-15, EV-16 |

## Appendix C. Third-party component licence review

Licences below are what we believe from public sources; each must be re-verified from the project's licence file at adoption time and recorded in the adopting PR.

| Component | Purpose | Licence (to verify) | Phase |
|---|---|---|---|
| vLLM | Serving | Apache-2.0 | P3a |
| SGLang | Serving alternative | Apache-2.0 | P3a (if needed) |
| Ollama | Dev and free-GPU serving | MIT | Existing |
| LangGraph | Turn loop / orchestration | MIT | Existing |
| τ²-bench | External benchmark | Check repository licence | P0 |
| Chatwoot | Channel | MIT for core; `enterprise/` directory under a separate licence (check) | P4 |
| Shopify Admin API | Integration | Shopify API terms; app/partner terms | P4 |
| Authlib | OIDC client | BSD-3-Clause | P1 (D-13; library confirmed in the adopting PR) |
| Keycloak | Identity provider (self-hosted) | Apache-2.0 | P1 (D-32) |
| Mailpit or similar SMTP sink | Test email sink | MIT (to verify) | P4 (tests only) |
| cryptography | Envelope encryption | Apache-2.0 / BSD | P1 |
| argon2-cffi | Password hashing (dev/demo only) | MIT | P1 (only if local per-user dev/demo accounts are added, D-32) |
| MABWiser | Bandits | Apache-2.0 | P7 (if chosen) |
| Vowpal Wabbit | Bandits | BSD-3-Clause | P7 (if chosen) |
| NumPy | Environment, bandits | BSD-3-Clause | P6 |
| Microsoft AGT | Optional interop | MIT (public preview) [MR §3.13] | Deferred |
| ActionProxy | Optional interop / pattern | Check repository licence | Deferred |
| OPA / Cedar | Optional policy back ends | Apache-2.0 | Deferred |
| Temporal | Durable workflows | MIT | Deferred |
| Models | See §10.3 | Apache-2.0 / MIT per Hub tags; custom licences excluded by default | P0, P3 |

## Appendix D. Glossary

| Term | Meaning |
|---|---|
| Intent | A proposed side effect (`ActionIntent`), never executed directly |
| Decision | The policy engine's outcome for an intent, with rule results and a facts snapshot |
| Grant | A single-use, hash-bound, expiring authorisation to execute one intent, consumed atomically with the idempotency claim |
| Fact | A typed value resolved from the system of record, used by policy |
| Domain pack | The set of actions, facts, tools, handlers, reason codes and schemas for one industry |
| Orchestrator | Top-level agent: path choice, budgets, final reply; proposes no actions |
| Supervisor | Mid-level agent producing a bounded plan over its workers; proposes no actions |
| Direct / supervised / single-agent path | The three per-request execution paths (§8.1) |
| Path table | Per request class, which path is used, justified by eval results |
| Work package (WP) | A coherent group of related tasks delivered in one PR |
| Decision slot | A recurring choice point where a selector ranks options |
| Available set | Options allowed by the policy mask and kept by the customer-rights filter and caps |
| Behaviour policy | The policy that actually chose the option shown to the customer; its probabilities are logged |
| Propensity | Probability the behaviour policy gave to the chosen option |
| Support / coverage | Whether, and how often, the behaviour policy gave positive probability to a target policy's choices |
| OPE | Off-policy evaluation: estimating a target policy's value from behaviour-policy logs |
| Shadow mode | A selector computes and logs would-be choices without affecting behaviour and without outcomes |
| Merchant ledger | Monetary entries from the system of record, each attributed to at most one decision |
| Consent record | Structured record from the channel adapter that the customer accepted specific offer terms |
| pass^k | Probability that all k trials of a scenario succeed |
| Policy leakage | Actions executed that the merchant's policy would not allow |
| Mandatory work package | A work package whose scope names MS-A, MS-B, MS-C or MS-P (§15.1) |
| Code-complete | Implemented to production standard, with automated tests that need no live credentials (§15.1) |
| Validation task | A task whose only work is external (for example a GPU run or the pilot); ticked only when done |
| External validation item (EV) | A pending external step in one of the seven allowed categories, tracked in §21.5 |
| Provisional default | A configuration value used until a validation result exists; flagged `provisional: true` and never used in claims |
