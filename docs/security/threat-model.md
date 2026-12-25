# Threat model

What could go wrong, what stops it, and which test proves it. Anything without a control is listed at the end.

**Protected:** money and orders, customers' personal data, the audit trail, and each business's separation from the others.

**Not trusted:** customers' messages, order notes and product text, model output, webhook bodies before their signature is checked, and operators beyond their role.

| Threat | Control | Test |
|---|---|---|
| A customer or injected text persuades the model to act | The model can only propose. Policy decides from database facts | `evals` adversary suite, `tests/policy` |
| The model alters a refused request until it passes, such as another country or a lower amount | A changed request for the same record is held until the customer has sent another message, then goes through policy as usual | `tests/agent/test_tool_help.py` |
| Code calls a payment or write tool directly | The executor needs a single-use grant bound to the exact request. Only `ActionService` issues them | `tests/executor/test_safe_execution.py::test_side_effects_are_reachable_only_through_the_executor` |
| A grant is altered, reused or expires | Hash of the request, consumed atomically with the idempotency key | `tests/executor` |
| A refund is split to stay under the approval limit | Cumulative $200 threshold per order, credit cap per customer, rolling business limits | `tests/policy`, `tests/executor/test_controls.py` |
| A retry or crash pays twice | Idempotency key sent to the provider, looked up before resending; resource blocked while unknown | crash tests in `tests/executor/test_safe_execution.py` |
| Two requests race on one order | Row locks taken before facts are read | concurrency tests, `evals/load.py` |
| An approval outlives the facts it was based on | Policy runs again at approval; a new reason needs a new approval | `test_approval_does_not_cover_a_new_reason` |
| An autonomous run spends too much or runs away | Run budgets, rolling limits, stop button, autonomy switch, abandoned-run cleanup | `tests/autonomy` |
| Marketing without consent | Consent is a policy fact; opt-outs beat older consent | `tests/policy/test_growth_rules.py`, `tests/integrations` |
| Someone guesses a password or passcode | scrypt, constant-time comparison, attempt limits shared by all API processes | `tests/api/test_auth.py` |
| A stolen session token | 8-hour expiry; signing out or changing a role ends every session | `tests/api/test_auth.py` |
| An operator exceeds their role | Role checked on every route; a test fails if a route is missing from the role table | `tests/api/test_business.py` |
| One business reads another's data | Row-level security under an unprivileged role | `tests/store/test_tenancy.py` |
| Forged or replayed webhooks | HMAC over the raw body, 2 MB limit, one row per delivery id, data always refetched | `tests/integrations` |
| History is edited | Database trigger; replay detects changed decisions | `tests/store`, `tests/policy` |
| A database or backup leak exposes conversations | With `PSA_DATA_KEY`, personal fields in the event log are encrypted per conversation; the key is not in the database | `tests/store/test_vault.py` |
| A customer asks to be erased | Their conversation keys are destroyed and their records blanked | `tests/api/test_business.py` |
| Test code with unguarded execution reaches production | The production image has no `evals` package; CI checks | CI, Docker job |
| Real money or a real shop is connected by accident | Live Stripe keys stop the app; Shopify stores must report themselves as development stores | `tests/tools`, `tests/integrations` |

## Accepted or open

- **The database owner can do anything**, including dropping the audit trigger. Ship the log to separate storage before relying on it against insiders.
- **Transcripts of model calls are stored unencrypted** until erased or expired, as are customer and order rows. Use disk encryption.
- **Messages stored before `PSA_DATA_KEY` was set can't be encrypted later**, because the log is append-only. Erasure reports how many remain readable.
- **The encryption key comes from an environment variable.** Use a secrets manager in production; a managed key service is not integrated.
- **Session tokens live in the browser's session storage**, so a script injected into the console could read one.
- **Attempt limits use the address of the direct peer.** Behind a proxy, configure it to pass client addresses or limits apply to everyone together.
- **Text sent to a hosted model leaves the system.** Use a self-hosted model for personal data, or agree terms with the provider.
- **No outside security review has been done.**
