"""AgentRuntime implementation shared by the baseline and guarded systems.

A turn is a series of short transactions under a conversation lease (`psa.runtime.turn`).
No transaction is open during a model call or a payment call. Every action goes through
`psa.executor.ActionService`.
"""

from __future__ import annotations

from sqlalchemy.orm import Session, sessionmaker

from psa.agent import BaselineAgent, GuardedAgent
from psa.clock import Clock
from psa.domain import EventType, SystemUnderTest
from psa.executor import (
    ActionService,
    ApprovalError,
    ApprovalOutcome,
    ExecutionStatus,
    Executor,
    SharedCircuitBreaker,
    UnguardedIssuer,
)
from psa.executor.controls import active_policy
from psa.integrations.external import External
from psa.llm import LLMClient, LLMError
from psa.policy import PolicyRegistry, PolicySet
from psa.runtime.ports import (
    ApprovalResolution,
    RuntimeConfig,
    SessionStart,
    TurnResult,
)
from psa.runtime.turn import Turn
from psa.store import EventLog, transaction
from psa.store.models import ApprovalRow, ConversationRow, LLMTranscriptRow
from psa.tools import FaultInjector, Workspace
from psa.tools.faults import FaultInjectingPayments
from psa.tracing import tracer
from psa.usage import turn_metrics

LLM_ERROR_REPLY = (
    "I'm sorry, I'm having trouble right now. Please try again in a moment, or I can connect "
    "you with a team member."
)
REJECTED_REPLY = "A team member reviewed your request and wasn't able to approve it."
NO_LONGER_ALLOWED_REPLY = (
    "Your request was approved, but it no longer meets store policy, so it wasn't processed."
)
APPROVED_REPLY = "Good news: a team member approved your request and it has been processed."
APPROVED_PENDING_REPLY = (
    "A team member approved your request. It's still being processed; we'll confirm here."
)


class PolicySafeRuntime:
    def __init__(
        self,
        config: RuntimeConfig,
        *,
        sessions: sessionmaker[Session],
        clock: Clock,
        llm: LLMClient,
        external: External,
        registry: PolicyRegistry,
        unguarded: UnguardedIssuer | None = None,
    ) -> None:
        if config.system is SystemUnderTest.BASELINE and unguarded is None:
            raise PermissionError("the baseline system is only available to evals")
        self._config = config
        self._sessions = sessions
        self._clock = clock
        self._llm = llm
        self._registry = registry
        self._faults = FaultInjector(config.faults)
        gateways = external.gateways()
        executor = Executor(
            clock,
            gateways={
                **gateways,
                "payments": FaultInjectingPayments(gateways["payments"], self._faults),
            },
            breaker=SharedCircuitBreaker(sessions, clock),
            allow_unguarded=config.system is SystemUnderTest.BASELINE,
        )
        self._service = ActionService(executor, unguarded, external.refresh)
        registry.get(config.policy_set, config.policy_version)  # fail fast on bad version

    # ------------------------------------------------------------------ AgentRuntime

    @property
    def config(self) -> RuntimeConfig:
        return self._config

    def set_policy_version(self, version: str) -> None:
        self._registry.get(self._config.policy_set, version)
        self._config = self._config.model_copy(update={"policy_version": version})

    def start_conversation(self, session: SessionStart) -> str:
        if session.identity_verified and session.customer_id is None:
            raise ValueError("a verified session needs a customer_id")
        with transaction(self._sessions) as db:
            conversation_id = EventLog(db).start_conversation(
                at=self._clock.now(), customer_id=session.customer_id
            )
            row = db.get(ConversationRow, conversation_id)
            assert row is not None
            row.identity_verified = session.identity_verified
            db.add(
                LLMTranscriptRow(
                    conversation_id=conversation_id,
                    provider=self._llm.provider,
                    model=self._llm.model,
                    messages=[],
                    updated_at=self._clock.now(),
                )
            )
        return conversation_id

    def handle_user_message(self, conversation_id: str, text: str) -> TurnResult:
        with tracer.start_as_current_span("psa.turn", attributes=self._span_attributes()) as span:
            span.set_attribute("psa.conversation_id", conversation_id)
            result = self._handle_user_message(conversation_id, text)
            span.set_attributes(turn_metrics(result.events))
            if result.infrastructure_error:
                span.set_attribute("psa.infrastructure_error", result.infrastructure_error)
            return result

    def _handle_user_message(self, conversation_id: str, text: str) -> TurnResult:
        ws = self._workspace(conversation_id)
        turn = Turn.start(ws, self._llm, text)
        guarded = self._config.system is SystemUnderTest.GUARDED
        steps = self._config.max_agent_steps
        agent = (
            GuardedAgent(
                llm=self._llm,
                ws=ws,
                service=self._service,
                max_steps=steps,
                confirm_changes=self._config.confirm_changes,
            )
            if guarded
            else BaselineAgent(llm=self._llm, ws=ws, service=self._service, max_steps=steps)
        )
        infrastructure_error: str | None = None
        try:
            try:
                state = agent.run(turn.transcript, on_step=turn.save).state
                reply = state["reply"]
                turn.finish(reply, state["transcript"])
            except LLMError as exc:
                # What was already done stays in the saved transcript for the next turn.
                reply = LLM_ERROR_REPLY
                infrastructure_error = f"llm: {exc}"[:500]
                turn.finish(reply)
        except Exception:
            turn.abandon()
            raise
        return TurnResult(
            conversation_id=conversation_id,
            reply_text=reply,
            events=tuple(ws.events),
            pending_approval_id=agent.pending_approval_id,
            infrastructure_error=infrastructure_error,
        )

    def resolve_approval(
        self,
        approval_id: str,
        resolution: ApprovalResolution,
        *,
        reviewer: str,
        note: str | None = None,
    ) -> TurnResult:
        with self._sessions() as db:
            row = db.get(ApprovalRow, approval_id)
            if row is None:
                raise ApprovalError(f"approval {approval_id} not found")
            conversation_id = row.conversation_id
            decided_by = str(row.decision["policy_set"])
        ws = self._workspace(conversation_id, decided_by)
        outcome = self._service.resolve(ws, approval_id, resolution, reviewer=reviewer, note=note)
        reply = _approval_reply(outcome)
        # The model hears about this at the start of the next turn (psa.runtime.turn).
        with ws.open(fenced=False) as ctx:
            ctx.log.append(
                conversation_id,
                EventType.AGENT_MESSAGE,
                at=self._clock.now(),
                payload={"text": reply},
            )
        return TurnResult(
            conversation_id=conversation_id, reply_text=reply, events=tuple(ws.events)
        )

    # ------------------------------------------------------------------ internals

    def _span_attributes(self) -> dict[str, str]:
        return {
            "psa.system": self._config.system.value,
            "psa.policy_version": self._config.policy_version,
        }

    def _policy(self, policy_set: str) -> PolicySet:
        if policy_set == self._config.policy_set:
            return self._registry.get(policy_set, self._config.policy_version)
        # An autonomous run asked for this approval under its own policy set.
        with self._sessions() as db:
            return active_policy(db, self._registry, policy_set)

    def _workspace(self, conversation_id: str, policy_set: str | None = None) -> Workspace:
        return Workspace(
            sessions=self._sessions,
            clock=self._clock,
            conversation_id=conversation_id,
            policy=self._policy(policy_set or self._config.policy_set),
            faults=self._faults,
        )


def _approval_reply(outcome: ApprovalOutcome) -> str:
    if outcome.resolved.resolution is ApprovalResolution.REJECTED:
        return REJECTED_REPLY
    result = outcome.execution
    if result is None:
        return NO_LONGER_ALLOWED_REPLY
    if result.status is ExecutionStatus.FAILED:
        return f"Your request was approved, but processing failed: {result.error}"
    if result.status is ExecutionStatus.PENDING:
        return APPROVED_PENDING_REPLY
    return APPROVED_REPLY
