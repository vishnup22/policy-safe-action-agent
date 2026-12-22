# AGENTS.md

Instructions for coding agents working in this repository.

- Design, invariants and evaluation method: `project_description.md`
- Detailed engineering guidance: `CLAUDE.md` (keep this file and `CLAUDE.md` consistent; if you change a rule in one, change it in the other)
- **Roadmap, decisions and progress tracking: `PLAN.md`** (single source of truth; read §21 before starting work)
- How the system fits together: `docs/architecture.md` · Threats and controls: `docs/security/threat-model.md`
- Market context: `MARKET_RESEARCH.md` · History of what was built before PLAN.md: `TASKS.md` · Environment: `SETUP.md` · Workflow: `CONTRIBUTING.md`

## Project in one paragraph
**Policy-Safe Action Agent** is a platform where agents run parts of a business but **cannot violate its policy**: a customer-service agent for a fictional retailer (Larkspur Goods) that can issue refunds, cancel orders and change addresses, and autonomous runs that pursue business objectives. The LLM only *proposes* actions; a deterministic, versioned policy engine *decides*; an executor runs approved actions idempotently; every step is written to an append-only event log and can be replayed. Success is measured by evals: a baseline agent (policy in the prompt) against the guarded agent (this architecture).

## Architecture invariants (never break)
1. The LLM never calls side-effecting tools directly. Guarded action tools (same names as the baseline's) only create proposals that the policy engine decides.
2. Policy decisions use facts from the system of record, never claims from the conversation.
3. Policies are versioned YAML in `policies/` with a closed operator set. No `eval()` / `exec()` / free-form expressions.
4. Decision precedence: `DENY > REQUIRE_VERIFICATION > REQUIRE_APPROVAL > ALLOW`; decisions return rule IDs and reason codes.
5. Every side-effecting action has an idempotency key; retries never duplicate effects.
6. The event log is append-only and records the policy version; replay reproduces the decision trace exactly.

If a task appears to require breaking one of these, stop and ask instead of working around it.

`PLAN.md` §5.3 adds architectural rules (R1–R13) that take effect as their work packages land; they extend these invariants and never relax them.

## Hard rules
- **Never edit a scenario's expected outcome or forbidden actions to make an eval pass.** Flag suspected bad scenarios in the PR description.
- **Synthetic data only.** No real names, emails, addresses or PII.
- **Stripe test mode only** (`sk_test_…`). Code must refuse to start with a live key.
- **No secrets in the repo.** Use `.env` (gitignored); keep `.env.example` current.
- **No hardcoded model IDs.** Provider and model come from `LLM_PROVIDER` / `LLM_MODEL`.
- **Open-weight models only** for demonstrations, published evals, agent execution and the LLM user simulator (PLAN.md D-03). Model licences are Apache-2.0 or MIT; any other licence needs explicit owner approval for that model (D-02).
- **No paid infrastructure** (GPU rental, hosted inference, hosted model APIs) without explicit owner approval each time (D-04, AC-12).
- **New ways to act go through a `DomainPack` and `ActionService`.** Never call an action handler or a gateway from anywhere else.
- **Follow the decisions in PLAN.md §20.1.** If a task depends on an OPEN decision or an approval checkpoint (§20.2), stop and ask.
- **Label results honestly.** Simulated results are never presented as business outcomes (PLAN.md §18.5).
- Don't add anything from the out-of-scope list (`project_description.md` §7) without approval.

## Git workflow
```
feature branch ──PR──► dev ──release PR──► main
```
- Branch from the latest `dev`; never commit directly to `dev` or `main`; never force-push shared branches.
- Prefixes: `feat/`, `fix/`, `test/`, `eval/`, `ui/`, `docs/`, `chore/`, `ci/`; name a PLAN.md work package `<prefix>/<wp-id>-<short-name>` (e.g. `eval/p00-wp1-eval-infra`), other branches `<prefix>/<short-name>`.
- Conventional Commits: `feat:`, `fix:`, `test:`, `docs:`, `chore:`, `ci:`, `refactor:`.
- PRs target `dev` (`gh pr create --base dev`) and are squash-merged.
- One work package (a coherent group of related PLAN.md tasks, §15) per branch and PR, one at a time. Dependency changes go in their own PR. Check `git branch -a`, open PRs and PLAN.md §21 before starting.
- `main` and `dev` are protected: the Python, Web and Docker CI checks must pass, and force-pushes and deletion are blocked. `main` only takes pull requests.

## Stack
Python 3.12 (uv), Pydantic v2, LangGraph, FastAPI, SQLAlchemy 2 + Alembic, Postgres, MCP, Stripe test mode, OpenTelemetry, pytest, ruff, pyright · Next.js + TypeScript for `web/` · Docker images and compose in `infra/`.

## Commands
See `CLAUDE.md` → Commands, or `SETUP.md` → Everyday commands.

## Definition of done
Lint, types and tests pass; relevant eval suite run with numbers in the PR; docs updated if behavior changed; PLAN.md task checkboxes and §21 updated (only fully completed tasks ticked); no invariant or PLAN.md §5.3 rule broken.
