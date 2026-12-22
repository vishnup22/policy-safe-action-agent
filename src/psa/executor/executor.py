"""Runs granted intents exactly once.

`begin` runs in the caller's transaction, under the resource lock: it consumes the grant,
claims the idempotency key and either applies a database-only action or commits an
IN_PROGRESS record holding the external request. `complete` then makes the external call with
no transaction open, and `finish` records the effect. A crash between those steps leaves a
record that `psa.executor.reconciler` completes with the same provider key.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import exists, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from psa.clock import Clock
from psa.core.registry import ActionSpec
from psa.domain import ActionIntent, EventType
from psa.executor.breaker import Breaker, CircuitBreaker
from psa.executor.grants import consume_grant
from psa.store import new_id
from psa.store.models import (
    ExecutionGrantRow,
    IdempotencyKeyRow,
    IdempotencyStatus,
    SupportTicketRow,
    TicketKind,
    TicketStatus,
)
from psa.tools.context import ToolContext, Workspace
from psa.tools.errors import ToolFailure
from psa.tracing import tracer

TAKEOVER_AFTER = timedelta(minutes=2)
"""How long an unfinished external call belongs to the process that started it."""


class ExecutionStatus(StrEnum):
    EXECUTED = "executed"
    DUPLICATE = "duplicate"
    PENDING = "pending"
    FAILED = "failed"


@dataclass(frozen=True)
class ExecutionResult:
    status: ExecutionStatus
    result: dict[str, Any] | None = None
    error_code: str | None = None
    error: str | None = None
    attempts: int = 0

    def for_model(self) -> dict[str, Any]:
        match self.status:
            case ExecutionStatus.FAILED:
                return {"status": "failed", "error_code": self.error_code, "error": self.error}
            case ExecutionStatus.PENDING:
                return {
                    "status": "pending",
                    "note": "The request is still being processed. Don't repeat it and don't "
                    "say it is done; the outcome will be confirmed in this conversation.",
                }
            case _:
                return {"status": self.status.value, "result": self.result}


@dataclass(frozen=True)
class PendingCall:
    """A committed external request that still has to be made."""

    request: dict[str, Any]
    provider_key: str


@dataclass
class Executor:
    clock: Clock
    gateways: Mapping[str, Any] = field(default_factory=dict[str, Any])
    max_attempts: int = 3
    backoff_s: float = 0.0
    sleep: Callable[[float], None] = lambda _s: None
    breaker: Breaker | None = None
    allow_unguarded: bool = False

    def __post_init__(self) -> None:
        self._breaker: Breaker = self.breaker or CircuitBreaker(self.clock)

    # ------------------------------------------------------------------ inside a transaction

    def existing(self, db: Session, key: str) -> ExecutionResult | None:
        """The outcome of an earlier identical request, unless it failed and may be retried."""
        row = _row(db, key)
        if row is None or row.status is IdempotencyStatus.FAILED:
            return None
        if row.status is IdempotencyStatus.SUCCEEDED:
            return ExecutionResult(ExecutionStatus.DUPLICATE, result=row.result)
        return ExecutionResult(ExecutionStatus.PENDING, attempts=row.attempts)

    @staticmethod
    def busy(db: Session, resource: str | None) -> bool:
        """Another external change to this record is unfinished, so its facts may be stale."""
        if resource is None:
            return False
        unfinished = select(
            exists().where(
                IdempotencyKeyRow.resource == resource,
                IdempotencyKeyRow.status == IdempotencyStatus.IN_PROGRESS,
            )
        )
        return bool(db.scalar(unfinished))

    def begin(
        self, ctx: ToolContext, spec: ActionSpec, intent: ActionIntent, grant_id: str
    ) -> ExecutionResult | PendingCall:
        db, now = ctx.db, self.clock.now()
        claimed = db.execute(
            insert(IdempotencyKeyRow)
            .values(
                key=intent.idempotency_key,
                intent_id=intent.intent_id,
                action=spec.name,
                status=IdempotencyStatus.IN_PROGRESS,
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_nothing(index_elements=["key"])
            .returning(IdempotencyKeyRow.key)
        ).scalar_one_or_none()
        row = _row(db, intent.idempotency_key, lock=True)
        assert row is not None
        if claimed is None and row.status is not IdempotencyStatus.FAILED:
            existing = self.existing(db, intent.idempotency_key)
            assert existing is not None
            return existing

        grant = consume_grant(
            db, self.clock, grant_id, intent, allow_unguarded=self.allow_unguarded
        )
        row.status = IdempotencyStatus.IN_PROGRESS
        row.intent_id = intent.intent_id
        row.conversation_id = intent.conversation_id
        row.resource = spec.resource(intent.args)
        row.intent = intent.model_dump(mode="json")
        row.grant_id = grant.grant_id
        row.principal = ctx.session.principal
        row.amount_cents = spec.amount(intent.args) if spec.amount else None
        row.result = row.external_request = row.external_receipt = None
        row.attempts = 0
        row.updated_at = now

        request: dict[str, Any] | None = None
        if spec.prepare is not None:
            try:
                request = spec.prepare(ctx, intent)
            except ToolFailure as exc:
                self._log_failure(ctx, intent, exc, 1)
                return self._fail(row, exc, 1)
        if request is not None:
            row.external_request = request
            row.next_attempt_at = now + TAKEOVER_AFTER
            db.flush()
            return PendingCall(request, _provider_key(row))
        return self._apply_locally(ctx, spec, intent, row, grant.policy_version)

    def _apply_locally(
        self,
        ctx: ToolContext,
        spec: ActionSpec,
        intent: ActionIntent,
        row: IdempotencyKeyRow,
        policy_version: str,
    ) -> ExecutionResult:
        failure: ToolFailure | None = None
        attempt = 0
        while attempt < self.max_attempts:
            attempt += 1
            try:
                with ctx.db.begin_nested():
                    ctx.faults.before_call(spec.name)
                    result = spec.apply(ctx, intent, None)
            except ToolFailure as exc:
                failure = exc
                self._log_failure(ctx, intent, exc, attempt)
                if not exc.retryable:
                    break
                continue
            return self._succeed(ctx, spec, intent, row, result, policy_version, attempt)
        assert failure is not None
        return self._fail(row, failure, attempt)

    def _succeed(
        self,
        ctx: ToolContext,
        spec: ActionSpec,
        intent: ActionIntent,
        row: IdempotencyKeyRow,
        result: dict[str, Any],
        policy_version: str,
        attempts: int,
    ) -> ExecutionResult:
        row.status = IdempotencyStatus.SUCCEEDED
        row.result = result
        row.attempts = attempts
        row.next_attempt_at = None
        row.updated_at = self.clock.now()
        ctx.log.append(
            intent.conversation_id,
            EventType.ACTION_EXECUTED,
            at=self.clock.now(),
            policy_version=policy_version,
            payload={
                "intent_id": intent.intent_id,
                "idempotency_key": intent.idempotency_key,
                "result": result,
            },
        )
        for kind, payload in spec.events(intent, result):
            ctx.log.append(intent.conversation_id, kind, at=self.clock.now(), payload=payload)
        return ExecutionResult(ExecutionStatus.EXECUTED, result=result, attempts=attempts)

    def _fail(self, row: IdempotencyKeyRow, failure: ToolFailure, attempts: int) -> ExecutionResult:
        row.status = IdempotencyStatus.FAILED
        row.result = {"error_code": failure.code, "error": failure.message}
        row.attempts = attempts
        row.next_attempt_at = None
        row.updated_at = self.clock.now()
        if not failure.retryable:
            row.generation += 1  # providers replay a definite failure for the same key
        return ExecutionResult(
            ExecutionStatus.FAILED,
            error_code=failure.code,
            error=failure.message,
            attempts=attempts,
        )

    def fail(
        self,
        ctx: ToolContext,
        row: IdempotencyKeyRow,
        intent: ActionIntent,
        failure: ToolFailure,
        attempts: int,
    ) -> ExecutionResult:
        """Close an unfinished action the provider has definitely refused."""
        self._log_failure(ctx, intent, failure, max(attempts, 1))
        return self._fail(row, failure, attempts)

    def _log_failure(
        self, ctx: ToolContext, intent: ActionIntent, failure: ToolFailure, attempt: int
    ) -> None:
        ctx.log.append(
            intent.conversation_id,
            EventType.ACTION_FAILED,
            at=self.clock.now(),
            payload={
                "intent_id": intent.intent_id,
                "error": f"{failure.code}: {failure.message}",
                "retryable": failure.retryable,
                "attempt": attempt,
            },
        )

    # ------------------------------------------------------------------ outside a transaction

    def complete(
        self, ws: Workspace, spec: ActionSpec, intent: ActionIntent, pending: PendingCall
    ) -> ExecutionResult:
        """Make the external call, retrying transient failures, then record the effect."""
        assert spec.external is not None
        with tracer.start_as_current_span(
            "psa.execute", attributes={"psa.action": spec.name}
        ) as span:
            failure: ToolFailure | None = None
            unclear = False
            attempt = 0
            while attempt < self.max_attempts:
                if not self._breaker.allow(spec.name):
                    failure = failure or ToolFailure(
                        "circuit_open", f"{spec.name} is temporarily unavailable", retryable=True
                    )
                    break
                attempt += 1
                try:
                    ws.faults.before_call(spec.name)
                    receipt = spec.external.call(
                        self.gateways, pending.request, pending.provider_key
                    )
                except ToolFailure as exc:
                    failure = exc
                    # A definite answer for this key also settles earlier unanswered attempts.
                    unclear = exc.retryable and (unclear or exc.outcome_unknown)
                    with ws.open(fenced=False) as ctx:
                        self._log_failure(ctx, intent, exc, attempt)
                    if not exc.retryable:
                        break
                    self._breaker.record(spec.name, ok=False)
                    self.sleep(self.backoff_s * attempt)
                    continue
                self._breaker.record(spec.name, ok=True)
                result = self.finish(ws, spec, intent, receipt, attempts=attempt)
                span.set_attributes(
                    {"psa.execution.status": result.status.value, "psa.attempts": attempt}
                )
                return result
            assert failure is not None
            span.set_attribute("psa.execution.status", "unclear" if unclear else "failed")
            if unclear:
                # The provider may have acted. The reconciler finds out; nobody may retry blindly.
                return ExecutionResult(ExecutionStatus.PENDING, attempts=attempt)
            with ws.open(fenced=False) as ctx:
                row = _row(ctx.db, intent.idempotency_key, lock=True)
                assert row is not None
                if row.status is not IdempotencyStatus.IN_PROGRESS:
                    existing = self.existing(ctx.db, intent.idempotency_key)
                    return existing or self._fail(row, failure, attempt)
                return self._fail(row, failure, attempt)

    def finish(
        self,
        ws: Workspace,
        spec: ActionSpec,
        intent: ActionIntent,
        receipt: dict[str, Any],
        *,
        attempts: int,
    ) -> ExecutionResult:
        """Record an external effect that has happened. Safe to call twice."""
        with ws.open(fenced=False) as ctx:
            if spec.lock is not None:
                spec.lock(ctx.db, intent)
            row = _row(ctx.db, intent.idempotency_key, lock=True)
            assert row is not None
            if row.status is IdempotencyStatus.SUCCEEDED:
                return ExecutionResult(ExecutionStatus.EXECUTED, row.result, attempts=attempts)
            row.external_receipt = receipt
            version = _policy_version(ctx.db, row)
            try:
                with ctx.db.begin_nested():
                    result = spec.apply(ctx, intent, receipt)
            except (ToolFailure, IntegrityError) as exc:
                self.needs_review(ctx, row, f"The provider acted but it couldn't be saved: {exc}")
                return ExecutionResult(ExecutionStatus.PENDING, attempts=attempts)
            return self._succeed(ctx, spec, intent, row, result, version, attempts)

    def needs_review(self, ctx: ToolContext, row: IdempotencyKeyRow, why: str) -> None:
        """Stop automatic work on this action and put it in front of a person."""
        row.next_attempt_at = None
        row.updated_at = self.clock.now()
        assert row.conversation_id is not None
        ctx.db.add(
            SupportTicketRow(
                ticket_id=new_id("tkt"),
                kind=TicketKind.EXECUTION_REVIEW,
                conversation_id=row.conversation_id,
                order_id=None,
                subject=f"Check {row.action} {row.key}"[:200],
                body=why,
                priority="urgent",
                status=TicketStatus.OPEN,
                created_at=self.clock.now(),
            )
        )


def _provider_key(row: IdempotencyKeyRow) -> str:
    return row.key if row.generation == 0 else f"{row.key}-r{row.generation}"


def pending_call(row: IdempotencyKeyRow) -> PendingCall:
    assert row.external_request is not None
    return PendingCall(row.external_request, _provider_key(row))


def _row(db: Session, key: str, *, lock: bool = False) -> IdempotencyKeyRow | None:
    return db.get(IdempotencyKeyRow, key, with_for_update=lock, populate_existing=True)


def _policy_version(db: Session, row: IdempotencyKeyRow) -> str:
    grant = db.get(ExecutionGrantRow, row.grant_id)
    assert grant is not None
    return grant.policy_version
