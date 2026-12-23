# HTTP API

`create_app(*, runtime_factory, sessions, clock, settings)` builds the FastAPI app. It depends only on `psa.runtime.ports` for runtime behavior; `app.py` imports no agent, tool, executor or LLM code. The ASGI entrypoint `psa.api.main:app` injects `psa.runtime.factory.build_runtime`, a session factory for `DATABASE_URL` and `SystemClock`:

```bash
uv run uvicorn psa.api.main:app --port 8000
```

## Settings

`Settings` reads `DEMO_PASSCODE`, an `APP_AUTH_SECRET` of at least 32 characters, `WEB_ORIGIN` (default `http://localhost:3000`), and the optional `POLICY_SET`, `POLICY_VERSION`, `POLICIES_DIR`, `REPORTS_DIR` and `TOKEN_TTL_SECONDS`. Settings can be passed explicitly in tests or loaded from the environment and `.env`. The app never supplies a default passcode or signing key.

## Behavior

- Every route in `docs/contracts/api.md` is implemented.
- Login issues an HMAC-SHA256 signed, purpose-bound token with an expiry. Health and readiness are public, webhooks are checked by signature, and `/metrics` has its own token; every other route requires the session token.
- Looking up a customer by email identifies them but never sets `identity_verified`.
- Conversation pagination uses a stable timestamp and ID cursor.
- The runtime owns conversation, event and approval persistence. Approval resolution serializes callers with a PostgreSQL advisory transaction lock, and a repeated resolution returns 409.
- Policies come from `PolicyRegistry`. The detail endpoint returns the runtime's active version, and the diff endpoint compares two registered versions rule by rule.
- Eval endpoints read `EvalRunReport` JSON from the reports directory, excluding checkpoint files.
- Errors use the documented envelope, and CORS allows the configured web origin.

## Tests

Tests use the reference `FakeRuntime` with a persistence adapter and isolated Postgres fixtures; database tests skip when Postgres is unavailable. Contract tests validate every JSON example in `docs/contracts/api.md` against the response models.
