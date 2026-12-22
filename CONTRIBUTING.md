# Contributing

How changes move through the repository. Coding agents should also read `AGENTS.md`.

## Branching model
```
feat/… ─┐
fix/…  ─┼──PR (squash)──► dev ──release PR (merge commit)──► main
eval/… ─┘
```
| Branch | Purpose | Who writes to it |
|---|---|---|
| `main` | Stable, demo-ready releases | Release PRs from `dev` only |
| `dev` | Integration of finished features | Squash-merged feature PRs only |
| `<prefix>/<wp-id>-<short-name>` | One PLAN.md work package each | One contributor |

Prefixes: `feat/` feature · `fix/` bug · `test/` tests only · `eval/` scenarios or eval harness · `ui/` frontend · `docs/` documentation · `chore/` tooling, config · `ci/` pipelines.

Branches that deliver a [PLAN.md](PLAN.md) work package (a coherent group of related tasks, PLAN.md §15) are named `<prefix>/<wp-id>-<short-name>`, for example `eval/p00-wp1-eval-infra`; other branches `<prefix>/<short-name>`. Dependency changes go in their own PR.

Work on one work package at a time: finish and merge a branch before starting the next. Read PLAN.md §21 before starting.

## Day-to-day flow
```bash
# 1. Start from the latest dev
git switch dev && git pull

# 2. Create a branch for one work package
git switch -c eval/p00-wp1-eval-infra

# 3. Work in small commits
git add -p
git commit -m "feat(policy): evaluate REFUND_WINDOW rule"

# 4. Check before pushing (see SETUP.md for the full list)
uv run ruff check . && uv run pyright && uv run pytest

# 5. Push and open a PR into dev
git push -u origin HEAD
gh pr create --base dev --fill

# 6. After review and green CI: squash-merge and delete the branch
gh pr merge --squash --delete-branch
git switch dev && git pull
```

## Commit messages
[Conventional Commits](https://www.conventionalcommits.org/): `type(scope): summary`

- Types: `feat`, `fix`, `test`, `docs`, `chore`, `ci`, `refactor`, `perf`
- Scopes (suggested): `policy`, `agent`, `tools`, `executor`, `store`, `scheduler`, `api`, `evals`, `web`, `infra`
- Summary in imperative mood, at most 72 characters: `fix(executor): reuse idempotency key on retry`

## Pull requests
Every PR into `dev` includes:

- **What** changed and **why**
- **How it was tested**: commands run and results
- **Eval impact**: if agent, policy, prompt or tool behavior changed, the regression-suite table (unauthorized action rate, task success, false-refusal rate) before and after
- **Screenshots** for UI changes

Checklist:
- [ ] Branched from the latest `dev`, one work package only
- [ ] `ruff`, `pyright`, `pytest` pass locally (and the web checks for `web/` changes)
- [ ] Regression eval suite run if behavior changed; numbers in the description
- [ ] No architecture invariant broken (`AGENTS.md`)
- [ ] No secrets, no real PII, Stripe test keys only
- [ ] Docs and `.env.example` updated if needed
- [ ] PLAN.md task checkboxes (fully completed tasks only) and §21 updated

## Releases (`dev` → `main`)
Cut a release at milestones, with green CI. Both branches are protected: the Python, Web and Docker checks must pass, force-pushes and deletion are blocked, and `main` only takes pull requests.
```bash
gh pr create --base main --head dev --title "release: <milestone>" --body "<changes + eval summary>"
gh pr merge --merge
git tag -a v0.N.0 -m "<milestone>" && git push --tags
```
After a release, fast-forward `dev` to `main` so both branches point at the same commit.

## Recipes

### Adding or changing a policy rule
1. Edit or add YAML in `policies/`. A behavior change goes in a **new policy version** file.
2. Add unit tests on **both sides of every threshold** (for example, day 30 allowed, day 31 denied).
3. Add at least one eval scenario that exercises the rule.
4. Run `uv run python -m psa.policy.check policies/`, then the regression suite; paste the outcome diff in the PR.

### Adding an eval scenario
1. Create one YAML file in `evals/scenarios/<category>/` (format in `evals/README.md`).
2. Include the world overrides, session, persona and hidden goal, policy version, injected faults, expected outcome and final state, and forbidden actions.
3. Run `uv run python -m evals.validate evals/scenarios` and the policy consistency test (`tests/evals/test_policy_consistency.py`).
4. Never change an existing scenario's expected outcome to make a run pass. Raise it in the PR instead.

### Adding a tool
1. Read tools: add to the tool registry, the MCP server and both agents' tool lists.
2. Write (side-effecting) tools: reachable only through the executor, never directly from the guarded agent. Require an idempotency key.
3. Add tests for success, timeout, error and duplicate-call cases.

## Code style
- Python: ruff (lint and format), pyright (strict in `policy/` and `executor/`), type hints everywhere, Pydantic v2 models at boundaries.
- TypeScript: strict mode, ESLint.
- Keep side effects in `tools/` and `executor/`; keep the policy engine pure.
- Tests sit in `tests/`, mirroring `src/psa/`.
- Review every diff before merging; take extra care with `policy/` and `executor/`.
