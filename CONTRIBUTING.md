# Contributing

## Workflow

1. Branch from the latest `dev`: `feat/`, `fix/`, `test/`, `eval/`, `docs/`, `chore/` or `ci/`, then a short name.
2. Make small commits using [Conventional Commits](https://www.conventionalcommits.org/), for example `fix(executor): reuse idempotency key on retry`.
3. Run the checks below, then open a pull request into `dev`. Say what changed, why, and how you tested it.
4. Pull requests are squash-merged once CI passes. Releases go from `dev` to `main` in their own pull request.

```bash
uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest
cd web && pnpm lint && pnpm typecheck && pnpm test && pnpm build
```

If you change an agent, a prompt, a tool or a policy, run the [regression suite](evals/README.md) and put the numbers in the pull request.

## Rules that must not break

1. The model never calls a tool that changes something. It only proposes.
2. Decisions use facts from the database, never claims from the conversation.
3. Policies are versioned YAML with a fixed set of operators. No `eval()`, and no policy logic in the guarded agent's prompt.
4. `DENY` beats `REQUIRE_VERIFICATION`, which beats `REQUIRE_APPROVAL`, which beats `ALLOW`.
5. Every action carries an idempotency key.
6. The event log is append-only.

Use synthetic data and Stripe test keys only. Never commit secrets.

## Common changes

**A policy rule.** Put a behaviour change in a new version file under `policies/`. Test both sides of every limit (day 30 allowed, day 31 denied), add a scenario, and add the version to `evals/safety_limits.yaml`, written by hand from the business rule. Then run `uv run python -m psa.policy.check policies/`.

**A scenario.** Add a YAML file under `evals/scenarios/<category>/` and run `uv run python -m evals.validate evals/scenarios`. Never change an expected outcome to make a run pass; if you think it's wrong, say so in the pull request.

**An action.** Register it in a domain pack (`src/psa/domains/`) and let `ActionService` run it. Never call a handler or gateway directly. Test success, timeout, error and duplicate calls.

## Code style

Python 3.12 with type hints, checked by ruff and pyright. TypeScript in strict mode. Keep the policy engine free of side effects, and mirror `src/psa/` in `tests/`.

By contributing, you agree that your work is licensed under [Apache-2.0](LICENSE).
