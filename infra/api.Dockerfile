FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_DEV=1

COPY pyproject.toml uv.lock README.md LICENSE NOTICE ./
RUN uv sync --frozen --no-install-project

COPY alembic.ini ./
COPY alembic alembic
COPY config config
COPY policies policies
COPY src src
# No evals/: the unguarded baseline must not exist in a deployed image. Reports are mounted.
RUN uv sync --frozen

ENV PATH="/app/.venv/bin:$PATH"
RUN useradd --system --no-create-home psa && mkdir -p /app/evals/reports
USER psa
EXPOSE 8000
CMD ["uvicorn", "psa.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
