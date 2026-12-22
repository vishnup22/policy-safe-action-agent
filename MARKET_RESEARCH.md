# Market Research: Policy-Governed Agent Platform (E-commerce First)

**Research date:** 2026-12-03
**Scope:** competitive, technical and commercial landscape for a domain-independent, hierarchical, policy-governed agent platform, starting with e-commerce customer operations.
**Method:** public web sources only: vendor sites and docs, GitHub repositories, vendor blogs, analyst and third-party comparison pages, job postings and papers. No vendor was contacted, no product was trialled, and no paid model was invoked.

## How to read this document

Each claim carries a source-quality tag:

| Tag | Meaning |
|---|---|
| **[Official]** | The vendor's own documentation, repository, pricing page or engineering blog |
| **[Vendor claim]** | A result or metric the vendor reports about itself, without independent verification |
| **[Third-party]** | A comparison blog, review or analyst summary. Many are written by competitors, so figures are directional. |
| **[Unverified]** | A single secondary source, or sources that disagree |
| **[Repo]** | A fact about this repository, from the 2026-12-03 code analysis |
| **[Assessment]** | Our interpretation. It is not a fact about the market. |

**"Not documented" ≠ "missing".** Where a capability is absent from public material, this document says *unknown*. It never claims the competitor lacks it.

---

## 1. Key findings

1. **The core features are already commoditised.** E-commerce support agents that take order actions (refund, cancel, address change) under merchant rules, with human handoff and per-resolution pricing, are widely sold.
   - Vendors include Gorgias, Intercom Fin, Zendesk, Yuma, Siena, Hay.chat, Sierra and Decagon.
   - Reported prices cluster around **$0.90–$2.00 per resolution** [Third-party / Official, see §4.3].
   - Our repository's end-user feature set overlaps heavily with this category [Assessment].
2. **Deterministic pre-execution policy gates for agent tool calls are now available as open source.**
   - Microsoft's Agent Governance Toolkit (MIT; YAML, Rego or Cedar policies; public preview) [Official].
   - ActionProxy (YAML allow / require-approval / deny, one-time execution grants, policy re-checked before a grant is used) [Official].
   - General policy engines: OPA, Cedar and Cerbos.
   - Our "propose → decide → execute" pattern is therefore an established pattern, not a differentiator by itself [Assessment].
3. **Hierarchical orchestration is a framework feature, not a product.**
   - LangGraph supervisors (including nested supervisors), CrewAI's hierarchical process and OpenAI Agents SDK handoffs all provide it [Third-party / Official docs].
   - An open-source e-commerce project (Ignitic) already runs a super-agent over 14 specialist MCP-server agents [Official, early stage].
4. **"Deterministic eligibility, then learned ranking" is the established enterprise pattern for business optimisation.**
   - Pega Customer Decision Hub filters actions through engagement policies, then ranks them by Propensity × Context × Value × Levers using adaptive models [Official, Pega Academy].
   - Braze's Decisioning Studio (formerly OfferFit) uses contextual bandits for marketing decisions [Official].
   - A "policy mask + bandit" design would follow this pattern, not invent it [Assessment].
5. **Public benchmarks exist for exactly our problem.** Sierra's τ²-bench has a *retail* domain made of a written policy, tools and tasks, with "dual control" (the simulated user can also act). Its successor, τ³-bench, adds banking and voice [Official].
   - Our harness is similar in spirit, but its results can't be compared with anyone else's [Repo / Assessment].
6. **Open-weight serving has consolidated.** Hugging Face's TGI is in maintenance mode, and HF recommends vLLM or SGLang [Official].
   - Published τ-bench numbers for small open models are modest: one paper reports Qwen3-8B (thinking) at 25.0 vs Qwen3-30B-A3B-2507 (thinking) at 48.0 on τ-bench Airline [Third-party paper]. That supports caution about running small local models in production.
7. **Possible openings (hypotheses; they need customer validation):**
   - **Independent, measurable policy-compliance evidence for agent actions.** We found no public, comparable measurement of policy-violation rates from CX vendors. That doesn't mean vendors don't measure it internally.
   - **Self-hosted operation with open-weight models** for merchants with data-residency concerns. Hay.chat self-hosts but generates with OpenAI [Official]; Chatwoot Captain uses a customer-supplied OpenAI-compatible key [Official].
   - **Returns and refund abuse** is reported as a large cost: ~$100B of preventable loss in 2025 per Appriss, a vendor whose method differs from NRF's survey [Vendor claim].
   - **Agent-initiated commerce** (ACP, UCP) will require merchants to govern actions requested by buyers' agents [Assessment; protocols are early and their details have changed].

---

## 2. Our starting point [Repo]

From the 2026-12-03 repository analysis:

| Asset | Status |
|---|---|
| Pure, fail-closed policy engine | YAML policies, a closed operator set, facts read from the system of record, rule IDs and a facts snapshot on every decision |
| Idempotent executor | Key claim table, savepoint per attempt, bounded retries, circuit breaker, fault injection |
| Approval workflow | Policy is re-checked at execution time |
| Other workflows | Identity check by email plus postal code, durable follow-ups |
| Event log | Append-only; a database trigger blocks updates and deletes |
| Eval harness | 157 scenarios, LLM-simulated customer, independent audit, final-state judge, pass^k, regression gate |
| Model adapters | Ollama, any OpenAI-compatible server (including the HF router and vLLM), Anthropic |
| Console and observability | Operator console, OpenTelemetry tracing, Docker stack |

**Gaps:**
- No real-model eval results and no baseline yet.
- No tenancy, no real commerce integration and no customer-facing channel.
- One shared operator login.
- Model inference runs inside the database transaction.
- No replay engine.
- No business-outcome rewards and no logged action probabilities.
- One agent per conversation.

---

## 3. Competitor and project profiles

### 3.1 Sierra (enterprise CX agents)
- **Capabilities.** Sierra describes its product as an "Agent OS" for building, deploying and optimising agents across chat, voice, SMS, WhatsApp, email and ChatGPT [Third-party summary of official positioning].
  - Reported components (Agent OS 2.0) include Agent Studio, an Agent Data Platform for memory and context across interactions, and Live Assist for human escalation [Third-party: Sacra].
- **Evaluation.** Sierra authored τ-bench (ICLR 2025) and τ²-bench (retail, airline, telecom; dual control), now updated to τ³-bench [Official: GitHub].
- **Deployment.** "Forward Deployed Infrastructure Engineer" postings mention deployments in customer-owned cloud environments [Job posting, via aggregators].
- **Target customers.** Large consumer brands in finance, healthcare, telecom and commerce [Job posting].
- **Commercial model.**
  - Sierra's blog advocates outcome-based pricing, with consumption pricing for routing or greeter interactions [Official].
  - Reported contracts start around $150k per year, with roughly $1–$2.50 per resolution [Third-party, unconfirmed by Sierra].
- **Limitations.** Pricing, policy-enforcement internals and model hosting options aren't public; we found no public description of how Sierra enforces business rules deterministically [Unknown].
- **Overlap with us.** High on problem framing (policy-following customer-service agents, simulation-based evals). Our harness resembles τ-bench by design.

### 3.2 Decagon (enterprise CX agents)
- **Capabilities.** Agent Operating Procedures (AOPs): procedures written in natural language "combining the flexibility of natural language with the precision and rigor of code" [Official]. Third-party sources add:
  - AOPs can be versioned in Git;
  - Trace View shows how an AOP executed;
  - voice runs on the same AOPs.
- **Customers.** A Stripe case study reports a 65% cost reduction for a Stripe-integrated support deployment [Vendor claim, published by Stripe]. A reported ~$4.5B valuation in March 2026 [Unverified].
- **Commercial model.** Sales-led; per-conversation or per-resolution contracts [Third-party].
- **Limitations.** Third-party reviewers note that AOPs still need technical teams to configure and integrate [Third-party]. Internal enforcement details aren't public.
- **Overlap with us.** Medium. AOPs are procedural guidance; our policy engine is a separate deterministic gate. Whether AOP-defined tool steps are deterministically enforced is [Unknown].

### 3.3 Gorgias (SMB and mid-market e-commerce helpdesk + AI Agent)
- **Capabilities.** A Shopify-native helpdesk whose AI Agent resolves tickets end to end with native Shopify and e-commerce app actions [Official listing + Third-party].
- **Commercial model.**
  - The Shopify App Store lists the helpdesk from $10/month [Official].
  - AI Agent is reported at about $1.00 per resolution monthly or $0.90 annually, and a resolved AI conversation may also count as a billable ticket [Third-party, conflicting details].
- **Target customers.** Shopify merchants.
- **Overlap with us.** High on actions (refunds, cancellations, order edits). The way Gorgias constrains actions with merchant rules is only partly documented [Unknown].

### 3.4 Salesforce Agentforce
- **Capabilities.**
  - The Atlas reasoning engine plans and orchestrates actions; Salesforce engineering describes asynchronous, event-driven, graph-based workflows [Official blog].
  - **Topics** route requests and "define what actions are valid and which policies apply" [Official, Trailhead].
  - Actions are built from Flows, Apex, prompt templates and APIs.
  - The Einstein Trust Layer covers zero data retention, toxicity detection, grounding and prompt-injection defence [Official marketing].
- **Commercial model.**
  - Flex Credits at $500 per 100k credits; a one-action example costs 20 credits (≈$0.10).
  - Alternatively $2 per conversation; the two models can't be mixed in one org.
  - Per-user options: $5 per user per month (needs Flex Credits) and add-ons from $125 per user per month [Official pricing page].
- **Target customers.** Salesforce customers (enterprise).
- **Overlap with us.** Topic-scoped actions with policies is conceptually close to our action-scoped rules. Agentforce is tied to the Salesforce data platform.

### 3.5 BrazeAI Decisioning Studio (formerly OfferFit)
- **Capabilities.**
  - A reinforcement-learning decisioning layer for marketing use cases such as win-back, cross-sell and renewal.
  - Braze states it relies on **contextual bandits** [Official].
  - It sits "between your data systems and your customer engagement platform" [Official].
  - Two tiers: *Go* is self-serve inside Braze (optimises email for clicks); *Pro* is set up by an expert services team [Official docs].
- **Results.** A 92% conversion lift with $16M annualised value in one example [Vendor claim; no methodology found].
- **Commercial model.** Enterprise, sales-led; pricing not public [Unknown].
- **Overlap with us.** None today. This is the reference point for any "learning-based revenue optimisation" plan.

### 3.6 Pega Customer Decision Hub
- **Capabilities.**
  - **Engagement policies** come first (eligibility, applicability, suitability).
  - **Arbitration** then ranks the remaining actions by **P × C × V × L**: propensity from adaptive models, context weighting, business value and business levers [Official, Pega Academy; the adaptive-models module is archived and covers v8.8].
  - Adaptive models update incrementally in real time [Official].
- **Target customers.** Large enterprises (banking, telecom, insurance) [Assessment based on Pega's general positioning].
- **Commercial model.** Enterprise licensing; not researched in detail [Unknown].
- **Overlap with us.** Strong conceptual overlap with the planned "deterministic constraints + learned selection" design. Pega shows that the policy-then-learning split is an accepted architecture.

### 3.7 Intercom Fin and Zendesk AI agents (helpdesk incumbents)
- **Intercom Fin.**
  - $0.99 per resolution, at most one billed per conversation per period [Official help center].
  - "Procedure handoffs" are also billable outcomes, and a seat plan is required [Third-party].
- **Zendesk.**
  - AI agents are billed per automated resolution: no human escalation and no further customer activity for 72 hours.
  - Reported $1.50 per resolution committed, $2.00 pay-as-you-go [Third-party; Zendesk's official newsroom confirms outcome-based pricing].
- **Overlap with us.** Both own the helpdesk channel, where our agent would need to live.

### 3.8 Yuma AI and Siena AI (e-commerce support agents)
- **Yuma.**
  - Connects the Shopify store, helpdesk and other tools to perform agent actions [Official].
  - Charges per fully resolved ticket; a reported $14,400 volume floor [Third-party].
  - Supports Shopify, WooCommerce, Magento and custom backends [Official, comparison page].
- **Siena.** Per-conversation pricing plus a fixed fee [Third-party].
- **Automation claims.** "Up to 89%" automation for a named merchant [Vendor claim].
- **Overlap with us.** High on use case. Both are Shopify-ecosystem competitors for the same buyer.

### 3.9 Hay.chat (source-available, self-hostable e-commerce support)
- **Capabilities.**
  - An agent that "changes real orders" for Shopify and WooCommerce, with refunds and cancellations "handled by your rules".
  - Integrations reported: Shopify, WooCommerce, Wix, Stripe, Zendesk, HubSpot, Klaviyo and Twenty (310+ actions across 12 integrations).
  - Draft-approval mode, confidence thresholds, escalation rules.
  - Channels: web chat, WhatsApp, Instagram DMs, email [Official site + GitHub].
- **Architecture and data.** Source-available under the Hay Community License 1.0; self-host with Docker or use the hosted version. Data stored in the EU, generation by OpenAI (US) under standard contractual clauses [Official].
- **Commercial model.** Flat monthly plans with resolutions included. A press release cites $149 per month for 2,000 tickets [Vendor claim]. 30-day trial.
- **Target customers.** E-commerce and SaaS SMBs.
- **Overlap with us.** **Very high.** It's the closest public analogue to a productised version of our repo. Whether its rule enforcement is deterministic and separate from the model is [Unknown]; inspect the source before drawing conclusions.

### 3.10 Ignitic (open-source e-commerce operations agents)
- **Capabilities.**
  - A super-agent coordinates **14 specialist agents**, each mounted as an MCP server, with **190+ MCP tools** across Shopify, ads, CRM and support.
  - Self-hosted with one `docker compose up`.
  - Memory: checkpointed plus knowledge graph [Official README].
- **Stack.** Python 3.12, FastAPI, LangChain, LangGraph, Graphiti, MongoDB, Neo4j [Official].
- **Limitations.** The maintainers flag rough edges, incomplete test coverage and breaking changes before 1.0 [Official]. Licence, company and customers not verified.
- **Overlap with us.** It already implements the *hierarchical e-commerce operations* idea. Not to be confused with Ignitiv, an unrelated commerce consultancy.

### 3.11 Chatwoot + Captain (open-source helpdesk)
- **Capabilities.** An open-source omnichannel helpdesk with a Shopify integration on self-hosted installs (configured through a Shopify Partner app).
  - Captain, its AI agent, is available on paid self-hosted tiers using a customer-supplied OpenAI-compatible key [Official docs + Third-party].
  - Whether Captain can act on Shopify data isn't confirmed [Unknown].
- **Overlap with us.** It's a candidate **channel and integration partner** rather than a competitor for an open-source build. Its OpenAI-compatible key setting suggests open-weight servers could plug in [Assessment].

### 3.12 Parlant and Rasa CALM (controlled conversational agents)
- **Parlant.** An open-source "interaction control harness" for customer-facing agents: condition → action guidelines, multi-step "journeys" (SOPs) and explanation logs [Official README]. Licence reported as Apache-2.0 [Unverified].
- **Rasa CALM.** The LLM interprets intent; deterministic *Flows* decide the next step [Official]. Rasa Pro and Studio are commercial; on-prem is available.
- **Overlap with us.** Both control the *conversation*; our repo controls the *action*. They complement rather than replace a pre-execution policy gate [Assessment].

### 3.13 Microsoft Agent Governance Toolkit (AGT)
- **Capabilities.**
  - "Agent OS", a stateless policy engine that checks every agent action before it runs; reported p99 < 0.1 ms [Vendor claim].
  - YAML rules, OPA Rego and Cedar.
  - Zero-trust identity and signed delegation chains.
  - Four privilege "rings", a kill switch, Merkle-anchored audit logs, and a compliance package mapped to the EU AI Act, HIPAA and SOC 2 [Official].
  - Claims coverage of all 10 OWASP Agentic Top 10 risks [Vendor claim].
- **Integrations.** LangChain, AutoGen, CrewAI, Azure AI Foundry; Python, TypeScript and Go packages [Official / Help Net Security].
- **Status.** Announced April 2026. Public preview; may break before GA. MIT licence [Official]. Enforcement runs in middleware; one third-party document recommends containers for OS-level isolation [Third-party].
- **Overlap with us.** High on pre-execution gating and audit. AGT is framework-generic; we haven't found AGT documentation for resolving business facts from a system of record (order age, refundable amount) [Unknown], which is our engine's core.

### 3.14 ActionProxy (open-source approval gateway)
- **Capabilities.**
  - Sits between agents and tools.
  - Deterministic YAML policy chooses allow, require approval or deny.
  - Human approvals, **one-time execution grants**, policy **re-checked before a grant is used**, lifecycle evidence for audit [Official site + GitHub].
- **Caution.** Unrelated repositories with similar names and random-looking owner accounts appear in search results. Use only `github.com/ActionProxy/actionproxy`, and review it before running anything [Assessment].
- **Overlap with us.** **Very high** with our approvals-with-re-check design. Its execution grant is a useful idea for our W3 weakness (the executor doesn't require a decision) [Assessment].

### 3.15 Policy engines: OPA, Cedar, Cerbos
- **OPA.**
  - CNCF graduated, Rego language, broad scope [Official].
  - Core maintainers joined Apple in August 2025; the OPA blog states governance and licensing are unchanged [Official].
  - Styra's commercial products have an uncertain future [Unverified, conflicting].
- **Cedar.** AWS-originated, schema-based, supports validation and formal analysis [Third-party].
- **Cerbos.** A YAML policy decision point with REST/gRPC APIs, policy tests and audit [Third-party, vendor-written].
- **Fit.** These answer "is principal P allowed to do action A on resource R?" They don't fetch domain facts, so a fact-resolution layer like ours is still needed in front of them [Assessment].

### 3.16 Guardrail libraries: NeMo Guardrails, Guardrails AI
- **NeMo Guardrails** (Apache 2.0): input, output and dialog rails, plus structural tool-call checks (declared tool, arguments matching the JSON schema) [Third-party summary of docs].
- **Guardrails AI**: validation of output structure [Third-party].
- **Fit.** Neither replaces business-policy authorisation [Assessment].

### 3.17 Durable execution: Temporal
Temporal runs model and tool calls as Activities that are retried and not re-executed after a crash. Integrations exist for Pydantic AI, the Vercel AI SDK and Gemini. Idempotency keys are still the developer's job for critical side effects [Official docs / tutorials].

**Fit.** It would replace part of our scheduler and the retry logic, and gives long waits for approvals. Consider it only when workflows span days or many steps [Assessment].

### 3.18 Orchestration frameworks
- **LangGraph** `langgraph-supervisor`: supervisor-of-supervisors hierarchies [Official docs].
- **CrewAI** `Process.hierarchical` with a manager agent [Third-party / docs].
- **OpenAI Agents SDK**: handoffs work like tool calls [Third-party].

**Fit.** Hierarchy is cheap to build with these. The hard parts are evaluation, safety and cost control [Assessment].

### 3.19 Open-weight serving and models
- **Serving.** TGI is in maintenance mode and HF recommends vLLM or SGLang [Official HF docs]. vLLM's built-in tool-call parsers (for example Hermes for Qwen3) are commonly used in papers [Third-party paper].
- **Model quality.** Reported scores vary widely by setup; pin versions and measure yourself [Third-party papers]:
  - BFCL v3: 72.4 (Qwen3-30B-A3B-2507 thinking), 68.2 (Qwen3-8B thinking).
  - τ-bench Airline: 48.0 vs 25.0 for the same two models.

### 3.20 Contextual-bandit tooling
- Options: Vowpal Wabbit (the long-standing reference implementation), MABWiser (IEEE 2019; batch and online), `contextualbandits` (research-oriented, by its own description), Fidelity's MAB2REC (AAAI-24; recommender-focused).
- 2026 maintenance status not verified [Third-party / Unverified].

### 3.21 Agentic commerce protocols
- **ACP** (OpenAI + Stripe) and **UCP** (Google + Shopify, announced at NRF in January 2026) define how AI agents discover products and check out.
- Sources disagree on ACP's launch date and later narrowed scope [Third-party, conflicting].
- July 2026 research reported 33 vulnerabilities across three agentic-commerce platforms [Third-party].
- **Fit.** Possible future demand for governing *buyer-agent-initiated* returns and refunds [Assessment, speculative].

---

## 4. Comparison matrices

### 4.1 Customer-operations agents

**Legend:** ✅ documented · ◐ reported by third parties · ❓ not found in public material (≠ absent)

| | Order actions | Deterministic policy gate (public) | Human approval / handoff | Self-host | Open-weight models | Public benchmark |
|---|---|---|---|---|---|---|
| Sierra | ◐ | ❓ | ◐ Live Assist | ◐ customer cloud (job posts) | ❓ | ✅ τ-bench authors |
| Decagon | ◐ | ◐ AOPs ("rigor of code") | ◐ | ❓ | ❓ | ❓ |
| Gorgias | ✅ Shopify | ❓ | ✅ helpdesk | ❌ SaaS [A] | ❓ | ❓ |
| Agentforce | ✅ Flows/Apex | ✅ Topics scope actions | ✅ | ❌ SaaS [A] | ❓ (model choice not researched) | ❓ |
| Intercom Fin | ✅ Procedures | ❓ | ✅ | ❌ SaaS [A] | ❓ | ❓ |
| Zendesk AI | ◐ | ❓ | ✅ | ❌ SaaS [A] | ❓ | ❓ |
| Yuma / Siena | ✅ / ◐ | ❓ | ◐ | ❓ | ❓ | ❓ |
| Hay.chat | ✅ 310+ actions | ◐ "your rules" | ✅ draft approval | ✅ source-available | ❌ OpenAI documented | ❓ |
| Ignitic | ✅ 190+ MCP tools | ❓ | ❓ | ✅ open source | ❓ | ❓ |
| Chatwoot Captain | ❓ | ❓ | ✅ helpdesk | ✅ (paid tier for Captain) | ◐ OpenAI-compatible key | ❓ |
| **This repo** | ✅ simulated | ✅ pure engine + facts | ✅ approvals + re-check | ✅ | ✅ Ollama, vLLM, HF router | ❌ no results yet |

[A] = our assessment from the delivery model, not a documented statement.

### 4.2 Governance and policy layers

| | Pre-execution gate | Policy language | Business-fact resolution | Approvals | One-time grants | Audit | Status |
|---|---|---|---|---|---|---|---|
| MS AGT | ✅ | YAML, Rego, Cedar | ❓ | ❓ | ❓ | ✅ Merkle-anchored | Public preview, MIT |
| ActionProxy | ✅ | YAML | ❓ | ✅ | ✅ | ✅ | Open source |
| OPA / Cedar / Cerbos | PDP only (decides, doesn't enforce) | Rego / Cedar / YAML | ❌ caller supplies input | ❌ | ❌ | ◐ Cerbos | Mature |
| NeMo Guardrails | Structural tool-call checks | Colang/config | ❌ | ❌ | ❌ | ◐ | Mature |
| Pega CDH | Eligibility rules | Pega rules | ✅ inside Pega | ◐ | ❌ | ✅ | Enterprise |
| **This repo** | ✅ | YAML, closed operator set | ✅ 19 typed facts from DB | ✅ with re-check | ❌ (W3 gap) | ✅ append-only log | Demo |

### 4.3 Reported pricing (verify before use)

| Vendor | Unit | Reported price | Quality |
|---|---|---|---|
| Intercom Fin | Resolution or procedure handoff | $0.99 | Official |
| Gorgias AI Agent | Resolution | $0.90 (annual) – $1.00 (monthly) | Third-party |
| Zendesk AI agents | Automated resolution | $1.50 committed / $2.00 PAYG | Third-party |
| Agentforce | Flex Credits / conversation | $500 per 100k credits (≈$0.10 per action) / $2 per conversation | Official |
| Sierra | Outcome or consumption | ~$150k+/yr platform; ~$1–2.50 per resolution | Third-party |
| Decagon | Conversation or resolution | Not public | Third-party |
| Hay.chat | Flat monthly | $149 for 2,000 tickets | Vendor press release |
| Yuma | Resolved ticket | Volume floor ~$14,400 | Third-party |

---

## 5. Findings by research topic

1. **Hierarchical multi-agent architectures.**
   - Available off the shelf in LangGraph, CrewAI and the OpenAI Agents SDK.
   - Ignitic applies a super-agent-plus-specialists design to e-commerce operations.
   - Salesforce describes Atlas as event-driven and graph-based.
   - We found no public evidence that a hierarchy, by itself, improves customer outcomes in CX; this is unproven either way [Assessment].
2. **Domain-independent platforms.** Sierra, Decagon and Agentforce position themselves as cross-industry, and AGT, OPA and Cedar are domain-agnostic. Domain independence is table stakes for platforms and a large cost for a small team [Assessment].
3. **Deterministic policy enforcement.**
   - Offered as open-source gates (AGT, ActionProxy) and as procedure layers (Decagon AOPs, Agentforce Topics, Rasa Flows, Parlant guidelines).
   - The less-documented piece is turning *system-of-record facts* into policy inputs with fail-closed semantics and audit snapshots, which our engine does [Repo; competitors ❓].
4. **Secure, idempotent execution.** Temporal and ActionProxy show that durable, once-only, grant-based execution is well understood. Stripe-level idempotency keys are standard. Our implementation is solid but not unique [Assessment].
5. **Open-weight deployments.** vLLM or SGLang for serving (TGI in maintenance). Ollama works for local use. Quality varies by model size; plan for evaluation on our own scenarios [Official / Third-party].
6. **Bandits and RL for business.** Proven commercially in *marketing decisioning* (Braze, Pega), where outcomes (clicks, conversions) arrive quickly and in volume. We found no public evidence of RL used for in-conversation support decisions [Unknown].
7. **Revenue, retention and cost.** CX vendors sell cost reduction per resolution. Revenue optimisation is sold by decisioning platforms (Braze, Pega). Returns abuse is reported at tens of billions [Vendor claims, figures differ].
8. **Self-hosted enterprise AI.** Self-host options exist (Hay.chat, Chatwoot, Ignitic, Rasa); enterprise leaders deploy into customer clouds (Sierra job postings). Self-hosting alone is not unique.
9. **Integrations and pricing.** Shopify plus a helpdesk (Gorgias, Zendesk, Intercom, Chatwoot) is the minimum integration surface. Outcome-based pricing at roughly $1 per resolution is the market anchor.
10. **Employment demand.**
    - Sierra's agent-engineering postings ask for production LLM systems, eval frameworks, agent tooling, RAG and prompt engineering [Job postings via aggregators].
    - Recruiter and vendor reports show growth in AI-engineer and agent-skill postings; DataCamp reports AI-engineer postings up 255% [Third-party; methods vary]. Many such roles are titled "AI Engineer" or "Software Engineer".
    - No employment outcome can be guaranteed by any feature.
11. **Projects to integrate instead of rebuilding:**
    - vLLM/SGLang (serving), LangGraph (orchestration);
    - τ²/τ³-bench (comparable evals), OpenTelemetry (already used);
    - Chatwoot (channel and helpdesk), Shopify Admin API (actions);
    - AGT or ActionProxy (an optional enforcement or interop layer), OPA/Cedar (optional policy back ends);
    - Vowpal Wabbit or MABWiser (bandits, maintenance to check);
    - Temporal (only if workflows get long-running).
12. **Underserved problems (hypotheses).**
    - (a) Merchants can't easily verify that an AI agent follows their refund and return policy; there's no public, comparable "policy leakage" metric.
    - (b) Self-hosted agents with open-weight models for data-sensitive merchants.
    - (c) Refund-abuse-aware decisions inside support conversations.
    - (d) Governing agent-initiated commerce actions.
    - All four need customer interviews before any build.

---

## 6. Classification

### Already commoditised (don't compete head-on)
- An e-commerce support agent with Shopify actions and human handoff.
- Per-resolution pricing.
- Generic pre-execution policy gates (AGT, ActionProxy).
- Generic policy engines (OPA, Cedar, Cerbos).
- Hierarchical orchestration frameworks.
- Guardrail and structured-output libraries.
- Model serving.
- Tracing.

### Worth building ourselves
- **Fact resolution from the system of record** (Shopify orders, refunds, fulfilments → typed facts), with fail-closed semantics and decision snapshots. It's our engine's core, and we found it less documented elsewhere.
- **A policy-compliance evaluation and measurement harness for merchants:** simulated adversarial customers, an independent audit and a "policy leakage" report. It builds on our strongest asset.
- **A thin adapter layer** (Shopify plus one helpdesk) so the gate can sit behind someone else's agent.

### Worth reusing
vLLM/SGLang, Ollama, LangGraph, τ²/τ³-bench, OpenTelemetry, Chatwoot, Shopify APIs, Vowpal Wabbit or MABWiser, and optionally AGT, ActionProxy or OPA/Cedar as interop targets.

### Potential competitive advantages (to be validated)
- **Independent, reproducible evidence:** the same eval run for baseline vs guarded, plus τ-bench-comparable numbers.
- **Self-hosted with open-weight models and an auditable action log.**
- **Deterministic decisions from business facts**, explainable through rule IDs and fact snapshots.

None of these is claimed to be unique.

### Realistic commercial entry points
1. **Policy-compliance audits and evals for merchants or agencies deploying AI support agents.** A service built on the existing harness; low build cost, and a direct test of willingness to pay.
2. **An open-source "action gate for Shopify agents"** that plugs into existing helpdesk agents, such as a Chatwoot integration or an MCP server for Shopify actions with policy and approvals.
3. **Refund and return decisioning for Shopify merchants** (policy plus abuse signals), sold alongside, not instead of, their helpdesk.
4. Later, only with data from a design partner: **offer optimisation** (refund vs store credit vs exchange) as a bandit within the policy-allowed set.

### Opportunities to contribute to existing platforms
- A business-fact resolver or e-commerce policy example for AGT or ActionProxy.
- A retail-policy scenario pack or results for τ²/τ³-bench.
- Tool-calling bug reports or fixes in vLLM's parsers for the models we use.
- A Chatwoot integration.

Each must be checked against that project's contribution guidelines first.

### Features that strengthen engineering employment prospects (no guarantee)
- Published, reproducible evals with an open-weight model on our suite **and** on τ²-bench retail, with failure analysis.
- Production hardening: model calls outside DB transactions, executor that only runs with a decision or grant, per-customer verification lockout, real operator identity.
- One real integration (a Shopify dev store and a helpdesk channel) running end to end.
- Accepted upstream contributions (AGT, ActionProxy, τ-bench, vLLM, Chatwoot).

These line up with skills named in agent-engineering postings: evals, agent tooling, production LLM systems and customer deployments.

### Complexity without clear commercial value (defer)
- A chief orchestrator with revenue, operations and risk supervisors: frameworks already provide it, there is no data yet, and it adds cost and evaluation burden.
- Hierarchical RL and offline RL before any logged production outcomes.
- Full domain independence before a second paying domain.
- An in-house helpdesk or omnichannel UI.
- A custom inference server.
- A new policy language beyond what YAML, Rego or Cedar cover.
- Multi-tenant SaaS before a design partner.

---

## 7. Recommended revisions to the proposed PLAN.md roadmap

The proposal under review (from the 2026-12-03 analysis) is to evolve into a hierarchical multi-agent platform with an orchestrator, supervisors, workers and RL. Recommended changes, ordered by measurable commercial value:

| # | Revision | Why (evidence) | Success measure |
|---|---|---|---|
| 1 | **Evidence first:** run our regression suite (baseline vs guarded) with an open-weight model, then run τ²-bench retail with the same model | The category is crowded and sells on claims (§3); public, comparable numbers are the clearest differentiator we control | Committed baseline; published τ²-bench retail score with a pinned version; failure analysis |
| 2 | **Harden the core path** (model calls outside DB transactions; executor accepts only an ALLOW decision or an approval grant, borrowing ActionProxy's grant idea; per-customer verification lockout; operator identity) | Needed for any real deployment; mirrors patterns in AGT and ActionProxy | Load test at concurrency > 1 with real latency; security tests |
| 3 | **One real integration** (Shopify dev store + one helpdesk channel, preferably open-source Chatwoot) instead of a domain-independent platform | Every competitor's minimum surface is Shopify plus a helpdesk (§5.9) | An end-to-end refund on a dev store, gated and audited |
| 4 | **"Policy leakage" report for merchants:** run the adversarial suite against the merchant's policy and agent | It builds on our strongest asset and tests demand quickly | 3–5 merchant or agency conversations; at least one pilot agreement (hypothesis to test) |
| 5 | **Interop instead of reinvention:** optional AGT, ActionProxy or OPA/Cedar adapter; vLLM/SGLang for serving | Gates and engines are commoditised (§1.2) | One adapter working with tests |
| 6 | **Instrument for learning** (candidates, mask results, chosen action, logprobs where available, business outcomes) | Bandits need logged propensities; Braze and Pega rely on outcome data | Logged decision dataset from pilots |
| 7 | **Conditional bandit pilot** on one bounded decision (resolution offer within the policy-allowed set) | Pega and Braze show the "eligibility then learned ranking" pattern | Offline evaluation shows lift before any online test |
| 8 | **Defer** the hierarchy, hierarchical RL, multi-domain and multi-tenant SaaS until #3–#7 show demand | §6 "complexity without clear value" | Revisit after pilot data |

**Hierarchy, if pursued later:** start with a deterministic router plus two workers on LangGraph, add agent identity to events, and keep the policy gate at the executor boundary for every agent.

---

## 8. Assumptions

- Our first buyers would be small and mid-sized Shopify merchants or the agencies that serve them, not large enterprises (Sierra, Decagon and Agentforce dominate there) [Assessment].
- Merchants care about refund and return policy compliance enough to pay for evidence of it [Hypothesis, untested].
- Open-weight models of the size we can afford to run (7–32B) are good enough for gated actions when the policy engine catches errors [Hypothesis; our real-model eval is still pending].
- Third-party pricing figures are within the right order of magnitude [Assumption].

## 9. Limitations

- Desk research only, in one session. No vendor demos, trials, interviews or code audits of competitors' repositories.
- Many sources are competitor-written comparison blogs (eesel, Fin, Richpanel, Voiceflow, Cerbos, Oso), and several conflict on pricing details.
- Vendor metrics (conversion lift, automation rates, cost reduction) are self-reported.
- Some cited secondary pages carry dates very close to the research date; check figures against the originals before external use.
- We didn't read the Hay.chat, Ignitic, ActionProxy or AGT source code. Statements about them come from their READMEs and sites.
- Employment-demand figures come from recruiter and vendor reports with differing methods and regions (one widely cited 260% figure is India-only).
- The "Unknown" cells in the matrices reflect missing public information, not confirmed gaps.

---

## 10. Sources (accessed 2026-12-03)

**Sierra**
- https://sierra.ai/kr/blog/outcome-based-pricing-for-ai-agents
- https://www.sacra.com/c/sierra
- https://research.contrary.com/company/sierra
- https://www.cloudtalk.io/blog/sierra-ai-pricing/
- https://fin.ai/learn/sierra-ai-pricing
- https://github.com/sierra-research/tau2-bench
- https://github.com/sierra-research/tau-bench
- https://proceedings.iclr.cc/paper_files/paper/2025/file/1b126cc38b8638e07bef37e7b2bb72bf-Paper-Conference.pdf
- https://jobs.thrivecap.com/companies/sierra-2-90e5d64d-40bb-415e-bbca-4108552c8ee9/jobs/46854704-software-engineer-agent
- https://builtin.com/job/forward-deployed-infrastructure-engineer/9769023
- https://latent.space/p/forward-deployed-engineers-aiewf

**Decagon**
- https://decagon.ai/resources/aop-the-future-of-cx
- https://decagon.ai/resources/pricing-ai-agent
- https://stripe.com/customers/decagon
- https://sacra.com/c/decagon/
- https://www.eesel.ai/blog/decagon-ai-pricing
- https://featurebase.app/blog/decagon-pricing

**Gorgias**
- https://apps.shopify.com/helpdesk
- https://www.eesel.ai/blog/gorgias-automate-pricing-per-resolution-2026
- https://myaskai.com/blog/gorgias-ai-agent-pricing-explained

**Salesforce Agentforce**
- https://www.salesforce.com/agentforce/pricing/
- https://www.salesforce.com/blog/flex-credits/
- https://www.salesforce.com/en-us/wp-content/uploads/sites/4/assets/pdf/agentforce/Flex-Credits-Rate-Card-11.30.26.pdf
- https://www.salesforce.com/agentforce/what-is-a-reasoning-engine/atlas/
- https://trailhead.salesforce.com/content/learn/modules/reasoning-in-artificial-intelligence/discover-the-atlas-reasoning-engine
- https://engineering.salesforce.com/?p=7147

**Braze Decisioning Studio (OfferFit)**
- https://www.braze.com/docs/user_guide/brazeai/decisioning_studio
- https://www.braze.com/resources/articles/what-is-offerfit
- https://www.braze.com/resources/articles/reinforcement-learning
- https://hightouch.com/blog/what-is-offerfit

**Pega**
- https://academy.pega.com/topic/action-arbitration/v3/in/69621
- https://academy.pega.com/module/adaptive-models/v1

**Intercom and Zendesk**
- https://intercom.com/help/en/articles/8205718-fin-resolutions
- https://stripe.com/customers/fin-ai
- https://zendesk.com/newsroom/articles/zendesk-outcome-based-pricing
- https://eesel.ai/blog/zendesk-automated-resolutions
- https://www.richpanel.com/learn/zendesk-ai-agents-guide

**Yuma and Siena**
- https://apps.shopify.com/yuma
- https://yuma.ai/compare-yuma/yuma-ai-vs-siena
- https://ycombinator.com/companies/yuma-ai
- https://www.eesel.ai/blog/siena-ai-vs-yuma-ai

**Hay.chat**
- https://hay.chat/
- https://github.com/hay-chat/hay-core
- https://hay.chat/uploads/hay-chat-fact-sheet.pdf
- https://hay.chat/docs/user-guide/faq/
- https://menafn.com/1111937619/Ecommerce-Customer-Service-AI-From-HayChat-Handles-2000-Tickets-A-Month-For-149

**Ignitic**
- https://github.com/Ignitic-AI/ignitic

**Chatwoot**
- https://github.com/chatwoot/chatwoot
- https://developers.chatwoot.com/self-hosted/configuration/features/integrations/shopify-integration-setup.md
- https://www.chatwoot.com/blog/introducing-captain

**Parlant and Rasa**
- https://github.com/emcie-co/parlant
- https://rasa.com/docs/learn/concepts/calm/
- https://rasa.com/calm

**Microsoft Agent Governance Toolkit**
- https://github.com/microsoft/agent-governance-toolkit
- https://opensource.microsoft.com/blog/2026/04/02/introducing-the-agent-governance-toolkit-open-source-runtime-security-for-ai-agents/
- https://techcommunity.microsoft.com/blog/linuxandopensourceblog/agent-governance-toolkit-architecture-deep-dive-policy-engines-trust-and-sre-for/4510105
- https://microsoft.github.io/agent-governance-toolkit/reference/comparison/
- https://www.helpnetsecurity.com/2026/04/03/microsoft-ai-agent-governance-toolkit/

**ActionProxy**
- https://actionproxy.com/
- https://github.com/ActionProxy/actionproxy

**OPA, Cedar and Cerbos**
- https://openpolicyagent.org/blog/note-from-teemu-tim-and-torin-to-the-open-policy-agent-community-2dbbfe494371
- https://www.osohq.com/post/opa-maintainers-join-apple-oss-community-to-maintain-styra-products
- https://www.cerbos.dev/blog/cerbos-vs-opa
- https://osohq.com/learn/opa-vs-cedar-vs-zanzibar
- https://cnoe-io.github.io/ai-platform-engineering/docs/security/rbac/feasibility-pdp-options

**Guardrails**
- https://www.lyzr.ai/blog/best-tools-for-ai-agent-guardrails-in-2026/
- https://respan.ai/market-map/compare/guardrails-ai-vs-nemo-guardrails

**Temporal**
- https://docs.temporal.io/ai
- https://pydantic.dev/docs/ai/integrations/durable_execution/temporal/
- https://ai.google.dev/gemini-api/docs/temporal-example

**Orchestration frameworks**
- https://reference.langchain.com/python/langgraph-supervisor
- https://docs.langchain.com/oss/python/multi-agent
- https://arize.com/blog/orchestrator-worker-agents-a-practical-comparison-of-common-agent-frameworks.md

**Serving and models**
- https://huggingface.co/docs/text-generation-inference/index
- https://arxiv.org/pdf/2511.05951
- https://arxiv.org/pdf/2610.19560

**Bandits**
- https://ieeexplore.ieee.org/document/8995418
- https://ojs.aaai.org/index.php/AAAI/article/view/30341/32374
- https://docsearch.algolia.com/mcp/docs/repo/david-cortes/contextualbandits

**Agentic commerce**
- https://www.checkout.com/blog/openai-acp-google-ucp-difference
- https://commercetools.com/blog/understanding-mcp-acp-ucp-in-agentic-commerce
- https://www.airwallex.com/us/blog/understanding-agentic-commerce-protocols

**Returns and refund abuse**
- https://apprissretail.com/2026-total-retail-loss-benchmark-report/
- https://nrf.com/blog/rethinking-return-fraud-in-retail
- https://chainstoreage.com/study-returns-shrink-totaled-nearly-800b-2025

**Employment demand**
- https://www.datacamp.com/resources/white-papers/state-of-ai-careers-2026
- https://www.cio.com/article/4134254/state-of-it-jobs-ai-sparks-rapidly-changing-market-for-skills.html
- https://www.randstad.com/tech-talent-report-2026/
- https://www.outlookbusiness.com/news/demand-for-agentic-ai-talent-rises-260-as-enterprises-embrace-ai-report
