# Setup

How to get a working development environment. Commands work in Git Bash or PowerShell on Windows and the same way on macOS and Linux unless noted.

## 1. Prerequisites

| Tool | Version | Install (Windows) | Check |
|---|---|---|---|
| Git | 2.45+ | `winget install Git.Git` | `git --version` |
| GitHub CLI | 2.60+ | `winget install GitHub.cli` | `gh auth status` |
| uv (Python manager) | latest | `winget install astral-sh.uv` | `uv --version` |
| Python | 3.12 | `uv python install 3.12` | `uv run python --version` |
| Node.js | 22 LTS or newer | `winget install OpenJS.NodeJS.LTS` | `node --version` |
| pnpm | 9+ | `npm install -g pnpm` | `pnpm --version` |
| Docker Desktop | latest | `winget install Docker.DockerDesktop` | `docker compose version` |
| Ollama (default model server) | latest | `winget install Ollama.Ollama` | `ollama --version` |

Optional:
- A **Stripe** account in test mode (secret key starting with `sk_test_`). Without one, refunds go through the built-in simulator.
- A **LangSmith** API key for tracing.

## 2. Clone
```bash
git clone https://github.com/vishnup22/-policy-safe-action-agent.git policy-safe-action-agent
cd policy-safe-action-agent
```

## 3. Environment variables
```bash
cp .env.example .env
```

| Variable | Example | Notes |
|---|---|---|
| `LLM_PROVIDER` | `ollama` | See §4 for the options |
| `LLM_MODEL` | `qwen2.5:14b` | Never hardcoded in code; must support native tool calling |
| `LLM_BASE_URL` | *(blank)* | Blank uses the provider default |
| `LLM_API_KEY` | *(blank)* | Needed only for hosted providers |
| `SIM_LLM_PROVIDER`, `SIM_LLM_MODEL`, … | `ollama`, `qwen2.5:14b` | Model for the simulated customer in evals |
| `DATABASE_URL` | `postgresql+psycopg://psa:psa@localhost:5433/psa` | Local Postgres from docker compose |
| `STRIPE_SECRET_KEY` | `sk_test_…` | Test mode only. The placeholder selects the simulator; a `sk_live_` key aborts startup |
| `PSA_TRACE_EXPORTER` | *(blank)*, `console`, `otlp` | Optional OpenTelemetry tracing; see §8 |
| `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_EXPORTER_OTLP_HEADERS` | `http://localhost:4318` | Standard OTLP settings, used when `PSA_TRACE_EXPORTER=otlp` |
| `LANGSMITH_API_KEY`, `LANGSMITH_TRACING`, `LANGSMITH_PROJECT` | | Optional |
| `APP_AUTH_SECRET` | 32+ random characters | Signs console session tokens |
| `DEMO_PASSCODE` | any string | Shared demo sign-in. Refused when `PSA_PROFILE` is `pilot` or `production` |
| `PSA_PROFILE` | `development` | `demo`, `eval`, `pilot` and `production` accept only the models listed in `config/models.yaml` |
| `PSA_DATA_KEY` | *(blank)* | Encrypts personal text in the event log. Set it before the first real conversation |
| `PSA_RETENTION_DAYS` | *(blank)* | Forget the text of older conversations |
| `SHOPIFY_SHOP`, `SHOPIFY_ACCESS_TOKEN`, `SHOPIFY_WEBHOOK_SECRET` | *(blank)* | A Shopify development store; see §10 |
| `MESSAGES_PROVIDER` | `simulated` | The only provider so far: messages are recorded, not sent |
| `OIDC_ISSUER`, `OIDC_AUDIENCE`, `OIDC_JWKS_URL` | *(blank)* | Company sign-in |
| `METRICS_TOKEN` | *(blank)* | Turns on `GET /metrics` |

The console reads its own `web/.env.local` (copy `web/.env.example`): `NEXT_PUBLIC_API_MODE` (`mock` or `live`), `NEXT_PUBLIC_API_URL` and `NEXT_PUBLIC_MOCK_PASSCODE`.

`.env` and `web/.env.local` are gitignored. Never commit real keys.

## 4. Models

The agent and the simulated customer can use any model with native tool calling.

**Local with Ollama (default, free, no key)**
```bash
ollama pull qwen2.5:14b
```
`.env`: `LLM_PROVIDER=ollama`, `LLM_MODEL=qwen2.5:14b`, and the same for `SIM_LLM_*`.

`LLM_PROVIDER=ollama` uses Ollama's native API and requests `LLM_NUM_CTX` (default 16384) on every call, so long conversations aren't silently truncated. The OpenAI-compatible endpoint (`ollama_openai`) can't set the context window, so avoid it unless the server default (`OLLAMA_CONTEXT_LENGTH`) has been raised.

Measured on a laptop with an RTX 3060 (6 GB) and 16 GB RAM, real guarded-agent turns:

| Model | In-window refund | Out-of-window refund | Time per turn |
|---|---|---|---|
| `qwen2.5:14b` | Looks up the order, refunds once | Denied, explains the 30-day window | ~115 s |
| `llama3.1` (8B) | Asks questions instead of acting | Same | ~15–35 s |

On a small GPU, run the full suite overnight, use a hosted provider, or use a free Colab T4 with [`evals/colab_eval.ipynb`](evals/colab_eval.ipynb). By default it screens a model on a few scenarios; `STAGE = "full"` runs the guarded-versus-baseline comparison. It saves its progress to Google Drive, so choosing **Run all** again continues an interrupted run.

**Other providers.** Set `LLM_PROVIDER`, `LLM_MODEL` and, where needed, `LLM_API_KEY` and `LLM_BASE_URL`:

| Provider | `LLM_PROVIDER` |
|---|---|
| LM Studio | `lmstudio` |
| OpenRouter | `openrouter` |
| Groq | `groq` |
| Hugging Face Inference Providers | `huggingface` |
| vLLM, llama.cpp or any OpenAI-compatible server | `openai_compat` with `LLM_BASE_URL` |
| Anthropic | `anthropic` |

Check that a model works with tools: `RUN_LIVE_LLM=1 uv run pytest -m llm`.

## 5. Install dependencies
```bash
uv sync                  # Python dependencies and dev tools into .venv
cd web && pnpm install   # console dependencies
```

## 6. Start local services
```bash
docker compose -f infra/docker-compose.yml up -d db                     # Postgres on port 5433
uv run alembic upgrade head                                              # create the schema
uv run python -m psa.seed load --seed 42 --now 2026-11-21T12:00:00Z      # synthetic Larkspur Goods data
```

To stop Postgres: `docker compose -f infra/docker-compose.yml down`. Data stays in the `psa-pgdata` volume.

## 7. Run the app
```bash
uv run uvicorn psa.api.main:app --reload --port 8000   # API      http://localhost:8000/docs
uv run python -m psa.scheduler                         # worker: follow-ups, reconciliation, scheduled runs
cd web && pnpm dev                                     # console  http://localhost:3000
```

For live mode, set `NEXT_PUBLIC_API_MODE=live` in `web/.env.local` and make sure `WEB_ORIGIN` (default `http://localhost:3000`) matches the console's address.

### Operators

The demo passcode signs in as an administrator. For named accounts:

```bash
uv run python -m psa.api.admin operator lee --role admin    # asks for a password (12+ characters)
uv run python -m psa.api.admin tenant acme "Acme Ltd"       # another business, kept separate
```

Autonomy starts off. An administrator switches it to shadow or live under **Settings**; objectives are created under **Business**.

### Everything in Docker
```bash
docker compose -f infra/docker-compose.yml --env-file .env up --build
```

This starts Postgres, runs migrations, loads the seed world (only into an empty database), then starts the API on port 8000, the follow-up worker and the console in live mode on port 3000. Containers read `.env`, except `DATABASE_URL`, which points at the `db` service. Models are reached at `http://host.docker.internal:11434` (Ollama on the host) unless `LLM_BASE_URL` and `SIM_LLM_BASE_URL` are set; a `localhost` URL won't work from inside a container. `PSA_API_PORT` and `PSA_WEB_PORT` change the published ports. Stop with `docker compose -f infra/docker-compose.yml down`.

## 8. Everyday commands
```bash
# Quality
uv run ruff check . && uv run ruff format --check .
uv run pyright
uv run pytest
uv run pytest tests/policy -q                     # one area
cd web && pnpm lint && pnpm typecheck && pnpm test && pnpm build

# Policies and scenarios
uv run python -m psa.policy.check policies/
uv run python -m evals.validate evals/scenarios

# Evals
uv run python -m evals.runner --suite regression --runtime fake   # offline harness check
uv run python -m evals.runner --suite regression                  # real model, 25 scenarios
uv run python -m evals.runner --suite full --trials 4 --workers 4 # all scenarios
uv run python -m evals.runner --suite regression --run-id <id> --resume   # continue an interrupted run
uv run python -m evals.runner.compare evals/reports/<id>.json --baseline <accepted.json>
uv run python -m evals.runner.gate evals/reports/<id>.json --baseline <accepted.json>

# The platform without a model: a compliant agent and an attacker (as in CI)
uv run python -m evals.runner --suite full --runtime compliant --systems guarded --workers 4 --run-id c1
uv run python -m evals.runner --suite full --runtime adversary --systems guarded --workers 4 --run-id a1
uv run python -m evals.runner.gate evals/reports/a1.json --baseline evals/baselines/adversary.json

# Synthetic comparisons of rankers and agent strategies (never business results)
uv run python -m evals.business rankers
uv run python -m evals.business agents

# Backups
sh infra/ops/backup.sh                            # writes backups/psa-<time>.dump
sh infra/ops/restore.sh <file> <new database>     # never overwrites a database
sh infra/ops/drill.sh                             # proves a backup restores

# Console end-to-end smoke tests (mock mode)
cd web && pnpm build && pnpm test:e2e             # set PW_CHANNEL=chrome to use an installed Chrome

# Console live-mode tests against the Docker stack (needs at least one report in evals/reports/)
cd web && E2E_LIVE=1 E2E_LIVE_PASSCODE=<DEMO_PASSCODE> E2E_BASE_URL=http://localhost:3000 pnpm test:e2e live
```

### Tracing
`PSA_TRACE_EXPORTER=console` prints spans to stdout. `PSA_TRACE_EXPORTER=otlp` sends them over OTLP/HTTP to `OTEL_EXPORTER_OTLP_ENDPOINT`: a local Jaeger (`docker run -p 16686:16686 -p 4318:4318 jaegertracing/all-in-one`, then `http://localhost:4318`), an OpenTelemetry collector, or LangSmith (`https://api.smith.langchain.com/otel` with `OTEL_EXPORTER_OTLP_HEADERS=x-api-key=<key>,Langsmith-Project=<project>`). The API, the follow-up worker and the eval runner read these settings. Each turn is one trace: `psa.turn` with `psa.llm.call`, `psa.tool`, `psa.policy.decide` and `psa.execute` spans inside it, and the turn's token, latency and cost totals on the `psa.turn` span.

## 9. Troubleshooting
| Symptom | Fix |
|---|---|
| `LF will be replaced by CRLF` warnings | The repo uses `.gitattributes` (LF). Run `git add --renormalize .` once. |
| Port 5433 already in use | Set `PSA_DB_PORT` to a free port and update `DATABASE_URL` to match |
| App exits with "live Stripe key detected" | Working as intended; use an `sk_test_` key or the placeholder |
| `uv` not found after install | Open a new terminal so PATH updates |
| Docker commands hang on Windows | Start Docker Desktop and wait for the engine to be running |
| Eval trials report infrastructure errors | The model server is down or crashed. Restart it and rerun with `--run-id <id> --resume` |
| Ollama crashes when loading a model on an older NVIDIA GPU | Start a second server with `OLLAMA_HOST=127.0.0.1:11435 OLLAMA_LLM_LIBRARY=cuda_v12 ollama serve` and point `LLM_BASE_URL` / `SIM_LLM_BASE_URL` at it. If that crashes too (seen with Ollama 0.40.19 on an RTX 3060), `OLLAMA_LLM_LIBRARY=vulkan` works but is slower, or use the Colab notebook |
| `uv sync` fails with "Access is denied" inside `.venv` | A sync tool such as OneDrive briefly locked the file. Run `uv sync` again |

## 10. Connect a Shopify development store

Only development stores in USD are accepted. The adapter has been tested against a fake store, so treat the first connection as a test.

1. In a Shopify partner account, create a development store and an app with the Admin API scopes `read_orders`, `write_orders`, `read_customers`, `read_products` and `read_fulfillments`. Orders older than 60 days also need `read_all_orders`.
2. Put the store's address, the Admin API access token and the app's client secret in `.env` (`SHOPIFY_*`). For several stores, point `SHOPIFY_CREDENTIALS_FILE` at a JSON file.
3. Subscribe the app to the topics in `HANDLED` (`src/psa/integrations/shopify/webhooks.py`: orders, refunds, fulfillments, customers, `customers/redact` and `app/uninstalled`), delivered to `https://<your API>/webhooks/shopify`.
4. In the console, go to **Settings → Connected stores** and connect it. It starts read-only, and the worker loads its data.
5. Switch to shadow and compare its recorded decisions with what you would have done. Switch to live only after that.
