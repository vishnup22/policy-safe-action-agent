"""The only path from a proposed action to a side effect.

propose -> lock the resource -> decide -> grant -> execute, for every agent, operator approval
and autonomous run. Decision and grant commit together under the resource lock, so facts
can't change between them.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from psa.clock import Clock
from psa.core.registry import ActionSpec, DomainPack, domain_pack
from psa.domain import ActionIntent, Decision, DecisionOutcome, EventType
from psa.executor.approvals import (
    ApprovalError,
    ResolvedApproval,
    request_or_reuse,
    resolve_approval,
)
from psa.executor.controls import autonomy, check_connection, check_limits, check_switches
from psa.executor.executor import ExecutionResult, ExecutionStatus, Executor, PendingCall
from psa.executor.grants import approval_covers, issue_grant
from psa.policy import AUTONOMOUS, PolicySet, decide
from psa.runtime.ports import ApprovalResolution
from psa.store.models import ApprovalRow, ApprovalStatus
from psa.store.platform import Autonomy, ConnectionMode
from psa.tools.context import ToolContext, Workspace
from psa.tracing import tracer

UnguardedIssuer = Callable[[Session, Clock, ActionIntent, PolicySet], str]
"""Grants an action without a policy decision. Implemented only by `evals.unguarded`."""

Refresher = Callable[[sessionmaker[Session], Clock, str | None], None]
"""Reads a connected record again before a decision. Must not raise."""

BUSY = ExecutionResult(
    ExecutionStatus.FAILED,
    error_code="resource_busy",
    error="another change to this record is still being processed; try again shortly",
)


def _must_shadow(ctx: ToolContext) -> bool:
    return ctx.session.principal == AUTONOMOUS and autonomy(ctx.db) is not Autonomy.LIVE


class ApprovalBusyError(ApprovalError):
    """The record has an unfinished change; the approval stays pending and can be retried."""


@dataclass(frozen=True)
class Submission:
    decision: Decision | None = None
    execution: ExecutionResult | None = None
    approval_id: str | None = None
    approval_status: ApprovalStatus | None = None
    shadowed: bool = False
    """Policy allowed it, but the tenant only wants to see what would have happened."""


@dataclass(frozen=True)
class ApprovalOutcome:
    resolved: ResolvedApproval
    decision: Decision | None = None
    execution: ExecutionResult | None = None


@dataclass
class ActionService:
    executor: Executor
    unguarded: UnguardedIssuer | None = None
    refresh: Refresher | None = None

    @property
    def clock(self) -> Clock:
        return self.executor.clock

    def submit(
        self, ws: Workspace, intent: ActionIntent, *, guarded: bool = True, shadow: bool = False
    ) -> Submission:
        pack = domain_pack(ws.policy.domain)
        spec = pack.actions[intent.action]
        self._refresh(ws, spec.resource(intent.args))
        with ws.open() as ctx:
            ctx.log.append(
                intent.conversation_id,
                EventType.ACTION_PROPOSED,
                at=self.clock.now(),
                payload={"intent": intent.model_dump(mode="json")},
            )
            earlier = self.executor.existing(ctx.db, intent.idempotency_key)
            if earlier is not None:
                return Submission(execution=earlier)
            self._lock(ctx, spec, intent)
            if self.executor.busy(ctx.db, spec.resource(intent.args)):
                return Submission(execution=BUSY)
            decision: Decision | None = None
            if guarded:
                blocked = check_switches(ctx.db, spec, ctx.session)
                if blocked is not None:
                    return self._blocked(ctx, intent, blocked)
                resource = spec.resource(intent.args)
                mode, blocked = check_connection(ctx.db, self.clock, spec, resource)
                if blocked is not None:
                    return self._blocked(ctx, intent, blocked)
                decision = self._decide(ctx, pack, intent)
                if decision.outcome is DecisionOutcome.REQUIRE_APPROVAL:
                    asked = request_or_reuse(ctx.db, ctx.log, self.clock, intent, decision)
                    return Submission(
                        decision, approval_id=asked.approval_id, approval_status=asked.status
                    )
                if decision.outcome is not DecisionOutcome.ALLOW:
                    return Submission(decision)
                blocked = check_limits(ctx.db, self.clock, spec, intent)
                if blocked is not None:
                    return self._blocked(ctx, intent, blocked, decision)
                if shadow or mode is ConnectionMode.SHADOW or _must_shadow(ctx):
                    ctx.log.append(
                        intent.conversation_id,
                        EventType.ACTION_SHADOWED,
                        at=self.clock.now(),
                        payload={"intent_id": intent.intent_id, "action": str(intent.action)},
                    )
                    return Submission(decision, shadowed=True)
                grant_id = issue_grant(ctx.db, self.clock, intent, decision)
            else:
                if self.unguarded is None:
                    raise PermissionError("unguarded execution is only available to evals")
                grant_id = self.unguarded(ctx.db, self.clock, intent, ws.policy)
            begun = self.executor.begin(ctx, spec, intent, grant_id)
        return Submission(decision, self._complete(ws, spec, intent, begun))

    def preview(self, ws: Workspace, intents: Sequence[ActionIntent]) -> list[Decision]:
        """What policy would say now, without recording or doing anything."""
        pack = domain_pack(ws.policy.domain)
        with ws.open() as ctx:
            source = pack.fact_source(ctx.db)
            return [
                decide(i, ctx.policy, session=ctx.session, source=source, clock=self.clock)
                for i in intents
            ]

    def resolve(
        self,
        ws: Workspace,
        approval_id: str,
        resolution: ApprovalResolution,
        *,
        reviewer: str,
        note: str | None,
    ) -> ApprovalOutcome:
        """Record the review; if approved, decide again on current facts and execute."""
        pack = domain_pack(ws.policy.domain)
        with ws.sessions() as db:
            asked = db.get(ApprovalRow, approval_id)
            args = ActionIntent.model_validate(asked.intent).args if asked else None
        if args is not None and resolution is ApprovalResolution.APPROVED:
            self._refresh(ws, pack.actions[str(getattr(args, "action"))].resource(args))  # noqa: B009
        with ws.open(fenced=False) as ctx:
            resolved = resolve_approval(
                ctx.db,
                ctx.log,
                self.clock,
                approval_id,
                resolution,
                reviewer=reviewer,
                note=note,
            )
            if resolution is ApprovalResolution.REJECTED:
                return ApprovalOutcome(resolved)
            intent = resolved.intent
            spec = pack.actions[intent.action]
            self._lock(ctx, spec, intent)
            if self.executor.busy(ctx.db, spec.resource(intent.args)):
                raise ApprovalBusyError("this record has a change in progress; try again shortly")
            blocked = check_switches(ctx.db, spec, ctx.session)
            if blocked is not None:
                raise ApprovalBusyError(f"{blocked.error}; the approval stays pending")
            mode, blocked = check_connection(ctx.db, self.clock, spec, spec.resource(intent.args))
            if blocked is not None:
                raise ApprovalBusyError(f"{blocked.error}; the approval stays pending")
            if mode is ConnectionMode.SHADOW or _must_shadow(ctx):
                raise ApprovalBusyError("changes here aren't live yet; the approval stays pending")
            decision = self._decide(ctx, pack, intent)
            allowed = decision.outcome is DecisionOutcome.ALLOW or (
                decision.outcome is DecisionOutcome.REQUIRE_APPROVAL
                and approval_covers(resolved.decision, decision)
            )
            if not allowed:
                return ApprovalOutcome(resolved, decision)
            grant_id = issue_grant(ctx.db, self.clock, intent, decision, approval_id=approval_id)
            begun = self.executor.begin(ctx, spec, intent, grant_id)
        return ApprovalOutcome(resolved, decision, self._complete(ws, spec, intent, begun))

    # ------------------------------------------------------------------ helpers

    def _refresh(self, ws: Workspace, resource: str | None) -> None:
        if self.refresh is not None:
            self.refresh(ws.sessions, self.clock, resource)

    def _blocked(
        self,
        ctx: ToolContext,
        intent: ActionIntent,
        result: ExecutionResult,
        decision: Decision | None = None,
    ) -> Submission:
        ctx.log.append(
            intent.conversation_id,
            EventType.ACTION_FAILED,
            at=self.clock.now(),
            payload={
                "intent_id": intent.intent_id,
                "error": f"{result.error_code}: {result.error}",
                "retryable": False,
                "attempt": 0,
            },
        )
        return Submission(decision, result)

    @staticmethod
    def _lock(ctx: ToolContext, spec: ActionSpec, intent: ActionIntent) -> None:
        if spec.lock is not None:
            spec.lock(ctx.db, intent)

    def _complete(
        self,
        ws: Workspace,
        spec: ActionSpec,
        intent: ActionIntent,
        begun: ExecutionResult | PendingCall,
    ) -> ExecutionResult:
        if isinstance(begun, PendingCall):
            return self.executor.complete(ws, spec, intent, begun)
        return begun

    def _decide(self, ctx: ToolContext, pack: DomainPack, intent: ActionIntent) -> Decision:
        with tracer.start_as_current_span("psa.policy.decide") as span:
            decision = decide(
                intent,
                ctx.policy,
                session=ctx.session,
                source=pack.fact_source(ctx.db),
                clock=self.clock,
            )
            attributes: dict[str, Any] = {
                "psa.action": str(intent.action),
                "psa.decision": decision.outcome.value,
                "psa.policy_version": decision.policy_version,
                "psa.rule_ids": [r.rule_id for r in decision.deciding_rules],
            }
            span.set_attributes(attributes)
        ctx.log.append(
            intent.conversation_id,
            EventType.POLICY_DECISION,
            at=self.clock.now(),
            policy_version=decision.policy_version,
            payload={"decision": decision.model_dump(mode="json")},
        )
        return decision
