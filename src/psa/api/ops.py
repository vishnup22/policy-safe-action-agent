"""Endpoints for the people running the service: readiness and metrics."""

from __future__ import annotations

import hmac
from collections.abc import Iterator

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from psa.clock import Clock
from psa.store.models import (
    ApprovalRow,
    ApprovalStatus,
    FollowUpRow,
    FollowUpStatus,
    IdempotencyKeyRow,
    IdempotencyStatus,
)
from psa.store.platform import (
    ConversationKeyRow,
    DeliveryStatus,
    RunRow,
    RunStatus,
    WebhookDeliveryRow,
)


def _gauges(db: Session, clock: Clock) -> Iterator[tuple[str, str, dict[str, int]]]:
    """(metric, help, tenant → value). Numbers and tenant ids only, never customer data."""
    unfinished = IdempotencyKeyRow.status == IdempotencyStatus.IN_PROGRESS
    stuck = IdempotencyKeyRow.next_attempt_at.is_(None)
    now = clock.now()
    queries = [
        ("psa_changes_unfinished", "External changes being confirmed", IdempotencyKeyRow,
         (unfinished,)),
        ("psa_changes_need_attention", "Changes no automatic retry could finish",
         IdempotencyKeyRow, (unfinished, stuck)),
        ("psa_approvals_pending", "Actions waiting for a person", ApprovalRow,
         (ApprovalRow.status == ApprovalStatus.PENDING,)),
        ("psa_follow_ups_overdue", "Follow-ups past their time", FollowUpRow,
         (FollowUpRow.status == FollowUpStatus.SCHEDULED, FollowUpRow.due_at < now)),
        ("psa_webhooks_failed", "Webhooks that ran out of attempts", WebhookDeliveryRow,
         (WebhookDeliveryRow.status == DeliveryStatus.FAILED,)),
        ("psa_runs_active", "Autonomous runs in progress", RunRow,
         (RunRow.status == RunStatus.RUNNING,)),
    ]  # fmt: skip
    for name, about, model, where in queries:
        rows = db.execute(
            select(model.tenant_id, func.count()).where(*where).group_by(model.tenant_id)
        )
        yield name, about, {tenant: count for tenant, count in rows}


def ops_routes(sessions: sessionmaker[Session], clock: Clock, metrics_token: str) -> APIRouter:
    router = APIRouter()

    @router.get("/api/ready")
    def ready() -> dict[str, str]:
        """200 only when the database answers and has the current schema; 503 otherwise."""
        with sessions() as db:
            db.execute(select(ConversationKeyRow.conversation_id).limit(1))
        return {"status": "ready"}

    @router.get("/metrics", include_in_schema=False)
    def metrics(authorization: str = Header(default="")) -> PlainTextResponse:
        if not metrics_token:
            raise HTTPException(404, "Metrics are off; set METRICS_TOKEN")
        if not hmac.compare_digest(authorization.encode(), f"Bearer {metrics_token}".encode()):
            raise HTTPException(401, "Bearer token required")
        lines: list[str] = []
        with sessions() as db:
            for name, about, values in _gauges(db, clock):
                lines += [f"# HELP {name} {about}", f"# TYPE {name} gauge"]
                lines += [f'{name}{{tenant="{t}"}} {n}' for t, n in sorted(values.items())]
        return PlainTextResponse("\n".join(lines) + "\n")

    return router
