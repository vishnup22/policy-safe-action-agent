"""Finishes external actions that a crash or an unanswered call left open.

Each open record is first looked up at the provider by its key. If the effect exists it is
recorded; if not, the same call is repeated with the same key, so the provider can't act
twice. After `max_attempts` a person is asked to check it.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from psa.clock import Clock
from psa.core.registry import ActionSpec, domain_pack
from psa.domain import ActionIntent, EventType
from psa.executor.executor import (
    TAKEOVER_AFTER,
    ExecutionResult,
    ExecutionStatus,
    Executor,
    PendingCall,
    pending_call,
)
from psa.policy import PolicyRegistry
from psa.store.models import ExecutionGrantRow, IdempotencyKeyRow, IdempotencyStatus
from psa.tools.context import Workspace
from psa.tools.errors import ToolFailure

DONE_REPLY = "Update: your earlier request has now been processed."
FAILED_REPLY = "Update: your earlier request couldn't be completed. Please ask again if needed."


@dataclass(frozen=True)
class Reconciled:
    key: str
    conversation_id: str
    status: ExecutionStatus


@dataclass
class Reconciler:
    sessions: sessionmaker[Session]
    clock: Clock
    executor: Executor
    registry: PolicyRegistry
    max_attempts: int = 8

    def run_due(self, *, limit: int = 20) -> list[Reconciled]:
        now = self.clock.now()
        with self.sessions.begin() as db:
            rows = db.scalars(
                select(IdempotencyKeyRow)
                .where(
                    IdempotencyKeyRow.status == IdempotencyStatus.IN_PROGRESS,
                    IdempotencyKeyRow.next_attempt_at <= now,
                )
                .order_by(IdempotencyKeyRow.next_attempt_at)
                .limit(limit)
                .with_for_update(skip_locked=True)
            ).all()
            for row in rows:
                row.attempts += 1
                # Our own lease, growing so a provider outage isn't hammered.
                row.next_attempt_at = now + TAKEOVER_AFTER * min(2**row.attempts, 32)
            keys = [row.key for row in rows]
        return [self._reconcile(key) for key in keys]

    def _reconcile(self, key: str) -> Reconciled:
        with self.sessions() as db:
            row = db.get(IdempotencyKeyRow, key)
            assert row is not None
            grant = db.get(ExecutionGrantRow, row.grant_id)
            assert grant is not None
            intent = ActionIntent.model_validate(row.intent)
            policy = self.registry.get(grant.policy_set, grant.policy_version)
            call, receipt, attempts = pending_call(row), row.external_receipt, row.attempts
        spec = domain_pack(policy.domain).actions[intent.action]
        ws = Workspace(self.sessions, self.clock, intent.conversation_id, policy)
        result = self._settle(ws, spec, intent, call, receipt, attempts)
        if result.status is not ExecutionStatus.PENDING:
            reply = DONE_REPLY if result.status is ExecutionStatus.EXECUTED else FAILED_REPLY
            with ws.open(fenced=False) as ctx:
                ctx.log.append(
                    intent.conversation_id,
                    EventType.AGENT_MESSAGE,
                    at=self.clock.now(),
                    payload={"text": reply},
                )
        return Reconciled(key, intent.conversation_id, result.status)

    def _settle(
        self,
        ws: Workspace,
        spec: ActionSpec,
        intent: ActionIntent,
        call: PendingCall,
        receipt: dict[str, object] | None,
        attempts: int,
    ) -> ExecutionResult:
        assert spec.external is not None
        gateways = self.executor.gateways
        try:
            if receipt is None:
                try:
                    receipt = spec.external.lookup(gateways, call.request, call.provider_key)
                except ToolFailure as exc:
                    if exc.code != "unknown":
                        raise
                if receipt is None:
                    receipt = spec.external.call(gateways, call.request, call.provider_key)
        except ToolFailure as exc:
            return self._not_settled(ws, intent, exc, attempts)
        return self.executor.finish(ws, spec, intent, receipt, attempts=attempts)

    def _not_settled(
        self, ws: Workspace, intent: ActionIntent, failure: ToolFailure, attempts: int
    ) -> ExecutionResult:
        with ws.open(fenced=False) as ctx:
            row = ctx.db.get(IdempotencyKeyRow, intent.idempotency_key, with_for_update=True)
            assert row is not None
            if row.status is not IdempotencyStatus.IN_PROGRESS:
                return ExecutionResult(ExecutionStatus.PENDING)
            if not failure.retryable:
                return self.executor.fail(ctx, row, intent, failure, attempts)
            if attempts >= self.max_attempts:
                self.executor.needs_review(
                    ctx, row, f"The provider still can't confirm this action: {failure.message}"
                )
        return ExecutionResult(ExecutionStatus.PENDING, attempts=attempts)


__all__ = ["Reconciled", "Reconciler"]
