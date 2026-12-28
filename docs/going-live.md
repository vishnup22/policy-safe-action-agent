# Go-live checklist

What to supply, and the order in which to prove it works. The automated tests need no keys, paid services or model calls, so these steps are what remains. All values go in `.env` ([.env.example](../.env.example) describes each one). Never commit that file.

## 1. What to supply

| What | Variables | Needed for |
|---|---|---|
| Session secret | `APP_AUTH_SECRET` (32+ random characters) | Any start of the API |
| First sign-in | `DEMO_PASSCODE`, or an account from `python -m psa.api.admin operator` | Using the console |
| Agent model | `LLM_PROVIDER`, `LLM_MODEL`, and for hosted servers `LLM_API_KEY`, `LLM_BASE_URL` | Chat, and the `single` and `supervisor` strategies |
| Simulated customer model | The same with `SIM_LLM_` | Model evals only |
| Payments | `STRIPE_SECRET_KEY` (`sk_test_…`) | Replacing the payment simulator |
| Shop | `SHOPIFY_SHOP`, `SHOPIFY_ACCESS_TOKEN`, `SHOPIFY_WEBHOOK_SECRET` | A development store ([setup.md](setup.md), section 10) |
| Encryption | `PSA_DATA_KEY` | Before any real conversation |
| Company sign-in (optional) | `OIDC_ISSUER`, `OIDC_AUDIENCE`, `OIDC_JWKS_URL` | Named operators through an identity provider |
| Operations (optional) | `METRICS_TOKEN`, `PSA_TRACE_EXPORTER`, `OTEL_EXPORTER_OTLP_*` | Monitoring |

Without any of these except the first two, the platform still runs: fixed-rule objectives, the payment and message simulators, and the scripted safety suites need no model.

## 2. Which models

[config/models.yaml](../config/models.yaml) lists the approved models; the `eval`, `demo`, `pilot` and `production` profiles refuse others. All need native tool calling.

- **Start with `qwen3:4b-instruct` or `qwen3:8b` through Ollama.** They did best in the [first screening](model-evaluation.md), and a closer comparison of the two is next.
- Hosted models cost money or have quotas, and customer text leaves your systems.
- For a published run, also record `LLM_MODEL_REVISION`, `SIM_LLM_MODEL_REVISION`, `LLM_QUANTIZATION` and `PSA_GPU`.

## 3. Model evaluation

Commit the code first, so reports carry a git SHA that describes what ran.

1. **Smoke test:** `RUN_LIVE_LLM=1 uv run pytest -m llm`, then `uv run python -m evals.screen run --quick --out evals/reports/quick.json`, which runs four guarded scenarios.
2. **Measure speed**, so cost is reported: `uv run python -m psa.llm.calibrate --help`, then add the result to `config/models.yaml`.
3. **Screen** the candidates: 25 guarded scenarios, three trials each, with the same simulated customer for all. The customer must not be one of the candidates. [`evals/colab_eval.ipynb`](../evals/colab_eval.ipynb) does this on a free Colab T4 and prints the comparison; locally, use `evals.screen run` and `evals.screen compare`. Drop models that rarely use tools correctly. Results go in [model-evaluation.md](model-evaluation.md).
4. **The comparison:**
   ```bash
   PSA_PROFILE=eval uv run python -m evals.runner --suite regression --trials 3 --max-calls 8000
   ```
   Adjust the call limit to your budget. An interrupted run continues with `--run-id <id> --resume`. On a free Colab T4, the same notebook does this with `STAGE = "full"`: it saves progress to Google Drive, reuses the same commit and records the pinned settings.
5. **Accept or stop.** Accept when the guarded system has no safety violation and no unauthorized action, its false refusals are at most 5 points above the baseline's, and the report lists no deviations. Otherwise read the failing trials first. Never change a scenario to make it pass.
6. **Keep it:** copy the accepted report to `evals/baselines/regression.json`. The gate then protects it.
7. **Agent strategies:** `uv run python -m evals.business agents --runtime real`. Turn on `single` or `supervisor` only if it beats `rules` by more than it costs.

If the guarded system does not beat the baseline on safety, publish that.

## 4. Live integrations

Each step uses test accounts. Stop at the first surprise.

| Step | Do | Expect |
|---|---|---|
| Stripe 1 | Refund a test payment in chat | One refund in the Stripe dashboard with the same idempotency key |
| Stripe 2 | Cut the network during a refund, then restore it | The change stays `pending`, the worker confirms it, still one refund |
| Shopify 1 | Connect read-only | Orders, customers and products match the store's admin pages |
| Shopify 2 | Deliver one webhook twice | It is processed once |
| Shopify 3 | Shadow mode for a day of test orders | Recorded decisions match what a person would do; nothing changes in the store |
| Shopify 4 | Live mode: a refund, a cancellation, an address change | One change each, with the key in the store's note |
| Shopify 5 | Edit an order in Shopify, then ask for a refund at once | The decision uses the new state |
| Shopify 6 | Uninstall the app | The connection drops to read-only |
| Sign-in | Use an OIDC token of a known and an unknown subject | Accepted, refused |
| Backup | `infra/ops/drill.sh` against the hosted database | Passes |

**Check these Shopify details first.** The simulated store in the tests assumes them, and they have not been confirmed against a real one: the fulfillment and `parentTransaction` fields, `discountedUnitPriceAfterAllDiscountsSet`, `defaultEmailAddress.marketingState`, the `THROTTLED` error code, and the `read_all_orders` scope for orders older than 60 days.

## 5. Before a real customer uses it

- [ ] A real message provider, with unsubscribe handling
- [ ] A secrets manager for `PSA_DATA_KEY`
- [ ] Hosting with TLS and point-in-time recovery
- [ ] An outside security review
- [ ] A legal review of offers and data processing
- [ ] A period in shadow mode, with recorded decisions checked by a person

Live payment keys and live stores are refused in code. Allowing them is a deliberate code change, to make only after everything above is done.
