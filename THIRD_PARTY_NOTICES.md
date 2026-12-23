# Third-party notices

This project's own code is under [Apache-2.0](LICENSE). It depends on the packages below, which keep their own licences. None of their source code is copied into this repository. Exact versions, including indirect dependencies, are in `uv.lock` and `web/pnpm-lock.yaml`. Licences are as declared in each package's metadata, read on 2026-12-22.

## API and worker (Python)

| Package | Licence |
|---|---|
| pydantic, pydantic-settings, PyYAML, FastAPI, SQLAlchemy, Alembic, Stripe, LangGraph, MCP SDK, PyJWT | MIT |
| Uvicorn, HTTPX | BSD-3-Clause |
| OpenTelemetry API, SDK and OTLP exporter, Anthropic SDK | Apache-2.0 |
| cryptography | Apache-2.0 or BSD-3-Clause |
| psycopg, psycopg-binary | LGPL-3.0-only |

## Console (JavaScript)

| Package | Licence |
|---|---|
| Next.js, React, Base UI, TanStack Query, clsx, Framer Motion, next-themes, Recharts, shadcn, Sonner, tailwind-merge, Zod | MIT |
| class-variance-authority | Apache-2.0 |
| lucide-react | ISC |
| Geist fonts | SIL Open Font License 1.1 |

## Licences to check before redistributing

- **LGPL-3.0:** `psycopg` and `psycopg-binary` (database driver), and the libvips library that comes with `sharp`, an optional image dependency of Next.js. Both are used unmodified, as separate libraries. Anyone who ships them, for example inside a Docker image, must pass on their licence terms and let recipients replace them.
- **MPL-2.0:** `certifi`, and `orjson` in part. `hypothesis` is used only in tests.
- **CC-BY-4.0:** `caniuse-lite`, browser data used when building the console.

## Models

No model weights are included. Each model has its own licence, recorded in [`config/models.yaml`](config/models.yaml). The evaluation and production profiles accept only models listed there under Apache-2.0 or MIT, or approved one by one.

This file is a summary, not legal advice.
