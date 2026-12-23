# Deployment

Two ways to put the project online: the console alone in mock mode, which needs no backend, or the full stack with a database, the API and a model.

## Console demo (mock mode)

The console runs entirely in the browser against deterministic fixtures: the five demo stories, the replay timeline, approvals, policy diffs and two eval runs. The login page shows the mock passcode (`larkspur-demo` unless `NEXT_PUBLIC_MOCK_PASSCODE` is set).

With the Vercel CLI, from `web/`:

```bash
vercel link --project policy-safe-action-agent
vercel deploy --prod --build-env NEXT_PUBLIC_API_MODE=mock --build-env ENABLE_EXPERIMENTAL_COREPACK=1
```

`ENABLE_EXPERIMENTAL_COREPACK=1` makes Vercel use the pnpm version pinned in `package.json`. Any static-capable Next.js host works the same way: build `web/` with `NEXT_PUBLIC_API_MODE=mock`.

## Full stack

The pieces are the ones `infra/docker-compose.yml` runs locally:

| Piece | Image or command | Notes |
|---|---|---|
| Postgres 16 | managed Postgres | `DATABASE_URL` must use the `postgresql+psycopg://` scheme; add `?sslmode=require` for most managed providers |
| Migrations and seed data | API image: `alembic upgrade head`, then `python -m psa.seed load --seed 42 --now 2026-11-21T12:00:00Z --if-empty` | Run once per deploy, before the API starts. The seed step skips a database that already has customers |
| API | `infra/api.Dockerfile` (`uvicorn psa.api.main:app` on port 8000) | |
| Worker | API image: `python -m psa.scheduler` | Follow-ups, unanswered payments, webhooks, outcomes and scheduled runs. Run at least one |
| Console | `infra/web.Dockerfile` with build args `NEXT_PUBLIC_API_URL=<public API URL>` and `NEXT_PUBLIC_API_MODE=live` | `NEXT_PUBLIC_*` values are baked in at build time |
| Model | a hosted provider reachable from the API | Free hosts have no GPU; use `groq`, `openrouter`, `huggingface` or `openai_compat` (see [setup.md](setup.md), section 4) |

API environment:

| Variable | Value |
|---|---|
| `DATABASE_URL` | managed Postgres URL, `postgresql+psycopg://…` |
| `PSA_PROFILE` | `demo`, `pilot` or `production` |
| `DEMO_PASSCODE` | shared passcode, demo profile only; pick a long random one |
| `PSA_DATA_KEY`, `PSA_RETENTION_DAYS` | encryption and retention |
| `METRICS_TOKEN` | bearer token for `/metrics` |
| `SHOPIFY_*` | a development store ([setup.md](setup.md), section 10) |
| `APP_AUTH_SECRET` | 32+ random characters: `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `WEB_ORIGIN` | the console's public origin, for CORS (for example `https://console.example.com`) |
| `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY` | hosted model settings; the same for `SIM_LLM_*` only if evals run there |
| `STRIPE_SECRET_KEY` | an `sk_test_` key, or leave the placeholder to use the simulator. A live key stops the app |
| `REPORTS_DIR` | directory with eval report JSON files for the eval dashboard (default `evals/reports`) |
| `PSA_TRACE_EXPORTER`, `OTEL_EXPORTER_OTLP_*` | optional tracing ([setup.md](setup.md), Tracing) |

### Authentication

Set `PSA_PROFILE=pilot` or `production` for anything beyond a demo: the shared passcode is then refused. Create the first administrator with `python -m psa.api.admin operator <name> --role admin`, or use company sign-in (`OIDC_*`) and pass `--subject`. Sessions are signed with `APP_AUTH_SECRET` and last `TOKEN_TTL_SECONDS` (8 hours by default). Serve the API and the console over HTTPS, and have the proxy pass client addresses, because sign-in limits use them.

### Before real data or real money

These are not optional, and some need work outside this repository:

- Set `PSA_DATA_KEY` before the first conversation, and store it apart from backups, ideally in a secrets manager.
- Give the API and worker a database user that is not a superuser. It must own the tables and be able to switch to `psa_app`.
- Schedule `infra/ops/backup.sh` (or the provider's point-in-time recovery) and run `infra/ops/drill.sh` regularly.
- Scrape `GET /metrics` and alert on `psa_changes_need_attention`, `psa_webhooks_failed` and `psa_follow_ups_overdue`. Use `GET /api/ready` for health checks.
- Run at least one worker. Without it, unanswered payments are never confirmed.
- Read the open risks in [security/threat-model.md](security/threat-model.md).
- Live Stripe keys and non-development Shopify stores are refused in code. Work through [going-live.md](going-live.md) before changing that.

### Checks after deploying

1. `GET /api/ready` returns `200`, and `GET /api/health` shows the expected policy version.
2. The console login works with the passcode, and `/conversations`, `/approvals` and `/policies` load without errors.
3. The live Playwright suite passes against the deployment: `E2E_LIVE=1 E2E_LIVE_PASSCODE=<passcode> E2E_BASE_URL=<console URL> pnpm test:e2e live` (it needs at least one eval report in `REPORTS_DIR`).
