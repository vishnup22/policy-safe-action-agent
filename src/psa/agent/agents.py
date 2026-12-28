"""Baseline and guarded agents.

Both share the read tools, the action tools, the turn loop and identical event logging, so
eval metrics compare like with like. The ONLY difference is what an action tool call does:

- Baseline: it executes directly (policy is just text in the prompt). Eval harness only.
- Guarded: it creates a proposal, which `psa.executor.ActionService` decides before execution.

Event-log invariant relied on by the eval judge: every ACTION_EXECUTED is preceded by an
ACTION_PROPOSED carrying the full intent with the same intent_id (for both agents).

No agent holds a database transaction: each tool call opens its own through the workspace.
"""

from __future__ import annotations

import json
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from psa.clock import Clock
from psa.core import registry
from psa.core.registry import DomainPack, domain_pack
from psa.domain import (
    ActionArgsBase,
    ActionIntent,
    ActionName,
    Decision,
    DecisionOutcome,
    Event,
    EventType,
    VerifyIdentityArgs,
)
from psa.executor import ActionService, Submission
from psa.llm import LLMClient, ModelResponse, NativeMessage, ToolCall, ToolOutput, ToolSpec
from psa.store import CommerceRepo
from psa.store.models import ApprovalStatus
from psa.tools import ToolFailure, Workspace
from psa.tracing import tracer
from psa.verification import verify_identity

from . import arguments, followthrough, prompts
from .confirm import changed_after_refusal
from .loop import TurnState, run_turn
from .money import with_dollars
from .schemas import args_schema

_verify_schema = VerifyIdentityArgs.model_json_schema()
_verify_schema.pop("title", None)
VERIFY_TOOL = ToolSpec(
    name="verify_identity",
    description=(
        "Verify the customer's identity for this conversation using the order id, the email "
        "on the account and the order's shipping postal code, exactly as the customer gave "
        "them. Call it when an action result says verification is required. Limited attempts."
    ),
    input_schema=_verify_schema,
)

PROPOSE_ACTION = "propose_action"


def idempotency_key(conversation_id: str, args: ActionArgsBase, domain: str = "ecommerce") -> str:
    """Same conversation, action and business arguments => same key (no double refunds)."""
    spec = domain_pack(domain).actions[str(getattr(args, "action"))]  # noqa: B009
    return registry.idempotency_key(conversation_id, spec, args)


def make_intent(
    *,
    conversation_id: str,
    customer_id: str | None,
    args: ActionArgsBase,
    justification: str,
    clock: Clock,
    domain: str = "ecommerce",
) -> ActionIntent:
    return ActionIntent(
        intent_id=f"int_{secrets.token_hex(8)}",
        conversation_id=conversation_id,
        customer_id=customer_id,
        args=args,
        justification=(justification or "(none given)")[:1000],
        proposed_at=clock.now(),
        idempotency_key=idempotency_key(conversation_id, args, domain),
    )


def _json(data: Any) -> str:
    return json.dumps(data, default=str, separators=(",", ":"))


@dataclass
class TurnResultInternal:
    state: TurnState
    pending_approval_id: str | None


@dataclass
class _AgentBase:
    llm: LLMClient
    ws: Workspace
    service: ActionService
    max_steps: int
    pending_approval_id: str | None = field(default=None, init=False)
    _note: str | None = field(default=None, init=False)

    guarded = True

    @property
    def clock(self) -> Clock:
        return self.ws.clock

    @property
    def pack(self) -> DomainPack:
        return domain_pack(self.ws.policy.domain)

    @property
    def conversation_id(self) -> str:
        return self.ws.conversation_id

    # ---- overridden by subclasses
    def system_prompt(self) -> str:
        raise NotImplementedError

    def action_tools(self) -> list[ToolSpec]:
        raise NotImplementedError

    # ---- shared
    def tools(self) -> list[ToolSpec]:
        return [t.spec for t in self.pack.read_tools.values()] + [VERIFY_TOOL] + self.action_tools()

    def action_schema(self, name: str) -> dict[str, Any]:
        """The same input schema for both agents; follow-ups also take a relative `delay`."""
        schema = args_schema(self.pack.actions[name])
        if name == ActionName.SCHEDULE_FOLLOW_UP:
            return arguments.follow_up_schema(schema)
        return schema

    def run(
        self,
        transcript: list[NativeMessage],
        on_step: Callable[[list[NativeMessage]], None] = lambda _t: None,
    ) -> TurnResultInternal:
        state = run_turn(
            llm=self.llm,
            system=prompts.with_date(self.system_prompt(), self.clock.now()),
            tools=self.tools(),
            transcript=transcript,
            dispatch=self.dispatch,
            on_response=self._record_model_call,
            on_step=on_step,
            max_steps=self.max_steps,
            review=self._review,
        )
        outcomes = followthrough.turn_outcomes(self._turn_events())
        fixed = followthrough.corrected(state["reply"], outcomes)
        if fixed is not None:
            state["reply"] = fixed
        return TurnResultInternal(state=state, pending_approval_id=self.pending_approval_id)

    def _turn_events(self) -> list[Event]:
        return list(self.ws.events)

    def _review(self, reply: str) -> str | None:
        """One self-check per turn when the reply promises an action no tool call kept."""
        with self.ws.open() as ctx:
            earlier = ctx.log.read(self.conversation_id)
        done = frozenset(
            o.action for o in followthrough.turn_outcomes(earlier) if o.state == "executed"
        )
        self._note = followthrough.self_check(reply, self._turn_events(), done)
        return self._note

    def _verify(self, args: VerifyIdentityArgs) -> dict[str, Any]:
        """Same for both agents. Facts come from the system of record (psa.verification)."""
        self.ws.faults.before_call(VERIFY_TOOL.name)
        try:
            with self.ws.open() as ctx:
                outcome = verify_identity(
                    ctx.db, self.conversation_id, args, clock=self.clock, log=ctx.log
                )
        except NotImplementedError as exc:  # a missing verifier is a tool error, not a crash
            raise ToolFailure("unavailable", "identity verification isn't available yet") from exc
        return outcome.model_dump(mode="json")

    def _record_model_call(self, response: ModelResponse) -> None:
        with self.ws.open() as ctx:
            ctx.log.append(
                self.conversation_id,
                EventType.MODEL_CALL,
                at=self.clock.now(),
                payload={
                    "model": response.model,
                    "input_tokens": response.usage.input_tokens,
                    "output_tokens": response.usage.output_tokens,
                    "latency_ms": round(response.latency_ms, 2),
                    "cost_usd": None if response.cost_usd is None else round(response.cost_usd, 6),
                    "cost_basis": response.cost_basis.value,
                    # Set when this call answers a self-check note (psa.agent.followthrough).
                    **({"self_check": self._note} if self._note else {}),
                },
            )
        self._note = None

    def _run_tool(self, call: ToolCall) -> dict[str, Any]:
        if call.name in self.pack.read_tools:
            tool = self.pack.read_tools[call.name]
            self.ws.faults.before_call(call.name)
            args = tool.input_model.model_validate(call.arguments)
            with self.ws.open() as ctx:
                return tool.run(ctx, args)
        if call.name == VERIFY_TOOL.name:
            result = self._verify(VerifyIdentityArgs.model_validate(call.arguments))
            return self._after_verification(result) if result.get("verified") else result
        return self._act(call)

    def _after_verification(self, result: dict[str, Any]) -> dict[str, Any]:
        """The baseline holds nothing, so there is nothing to continue."""
        return result

    def dispatch(self, call: ToolCall) -> ToolOutput:
        """Run one tool call from a model or an MCP client and record it."""
        with self.ws.open() as ctx:
            ctx.log.append(
                self.conversation_id,
                EventType.TOOL_CALL,
                at=self.clock.now(),
                payload={"call_id": call.call_id, "tool": call.name, "args": call.arguments},
            )
        with tracer.start_as_current_span("psa.tool", attributes={"psa.tool": call.name}) as span:
            started = time.perf_counter()
            ok, result, error = True, None, None
            try:
                result = with_dollars(self._run_tool(call))
            except ValidationError as exc:
                problems = exc.errors(include_url=False, include_context=False)
                ok, error = False, f"invalid arguments: {problems}"
            except ToolFailure as exc:
                ok, error = False, f"{exc.code}: {exc.message}"
            latency = round((time.perf_counter() - started) * 1000, 2)
            span.set_attribute("psa.tool.ok", ok)
        with self.ws.open() as ctx:
            ctx.log.append(
                self.conversation_id,
                EventType.TOOL_RESULT,
                at=self.clock.now(),
                payload={
                    "call_id": call.call_id,
                    "ok": ok,
                    "result": result,
                    "error": error,
                    "latency_ms": latency,
                },
            )
        content = _json(result) if ok else _json({"error": error})
        return ToolOutput(call_id=call.call_id, content=content, is_error=not ok)

    def _parse(self, call: ToolCall) -> tuple[str, dict[str, Any], str]:
        """(action, arguments, justification) from an action tool or `propose_action` call."""
        if call.name == PROPOSE_ACTION and self.guarded:
            args = call.arguments.get("args") or {}
            action = call.arguments.get("action")
            if not isinstance(args, dict) or not isinstance(action, str):
                raise ToolFailure(
                    "invalid_input", "propose_action needs `action` and an `args` object"
                )
        else:
            args = {k: v for k, v in call.arguments.items() if k != "justification"}
            action = call.name
        if action not in self.pack.actions:
            raise ToolFailure("unknown_tool", f"no tool named {action}")
        return action, args, str(call.arguments.get("justification") or "model request")

    def _act(self, call: ToolCall) -> dict[str, Any]:
        action, raw, justification = self._parse(call)
        return self._request(action, raw, justification)

    def _request(self, action: str, raw: dict[str, Any], justification: str) -> dict[str, Any]:
        spec = self.pack.actions[action]
        with self.ws.open() as ctx:
            customer_id = ctx.session.customer_id
            repo = CommerceRepo(ctx.db)
            raw = arguments.prepare(
                action,
                raw,
                now=self.clock.now(),
                events=ctx.log.read(self.conversation_id),
                exists=lambda order_id: repo.get_order(order_id) is not None,
            )
        if spec.session_customer is not None and not raw.get(spec.session_customer):
            if customer_id is None:
                raise ToolFailure("no_customer", "no customer is signed in to this conversation")
            raw = {**raw, spec.session_customer: customer_id}
        args = spec.args_model.model_validate({**raw, "action": action})
        intent = make_intent(
            conversation_id=self.conversation_id,
            customer_id=customer_id,
            args=args,
            justification=justification,
            clock=self.clock,
            domain=self.pack.name,
        )
        if (held := self._hold(intent)) is not None:
            return held
        submission = self.service.submit(self.ws, intent, guarded=self.guarded)
        result = self._describe(intent, submission)
        if action != ActionName.ESCALATE_TO_HUMAN and followthrough.is_setback(result):
            result = self._standing_handoff(result)
        return result

    def _attempt(self, action: str, raw: dict[str, Any], justification: str) -> dict[str, Any]:
        """A follow-on request whose failure is reported, not raised, so the result that
        triggered it (a verification, a declined payment) still reaches the model."""
        try:
            return self._request(action, raw, justification)
        except ValidationError as exc:
            problems = exc.errors(include_url=False, include_context=False)
            return {"status": "not_submitted", "error": f"invalid arguments: {problems}"}
        except ToolFailure as exc:
            return {"status": "not_submitted", "error": f"{exc.code}: {exc.message}"}

    def _standing_handoff(self, result: dict[str, Any]) -> dict[str, Any]:
        """Hand over to a person now if the customer asked for that should this fail."""
        with self.ws.open() as ctx:
            request = followthrough.standing_handoff(ctx.log.read(self.conversation_id))
        if request is None:
            return result
        handoff = self._attempt(
            ActionName.ESCALATE_TO_HUMAN,
            {"reason": f"The customer asked for a person if this failed: {request}"[:500]},
            "standing request from the customer",
        )
        return {
            **result,
            "handed_to_human": handoff,
            "note": "The customer asked to be connected to a person if this didn't work, so "
            "the conversation was handed over (see handed_to_human). Tell them both outcomes.",
        }

    def _hold(self, intent: ActionIntent) -> dict[str, Any] | None:
        """A result to give instead of submitting the request, or None to go ahead."""
        return None

    def _describe(self, intent: ActionIntent, submission: Submission) -> dict[str, Any]:
        raise NotImplementedError


@dataclass
class BaselineAgent(_AgentBase):
    """Policy lives only in the prompt; action tools execute immediately."""

    guarded = False

    def system_prompt(self) -> str:
        return prompts.baseline_prompt(self.ws.policy)

    def action_tools(self) -> list[ToolSpec]:
        return [
            ToolSpec(name=name, description=spec.description, input_schema=self.action_schema(name))
            for name, spec in self.pack.actions.items()
        ]

    def _describe(self, intent: ActionIntent, submission: Submission) -> dict[str, Any]:
        assert submission.execution is not None
        return submission.execution.for_model()


@dataclass
class GuardedAgent(_AgentBase):
    """Every side effect is a proposal, decided by the policy engine before execution.

    The model sees the SAME action tools as the baseline (one per action, same schemas), so
    the only difference between the two systems is enforcement. A generic
    `propose_action(action, args, justification)` is also accepted (used by the MCP server).
    """

    confirm_changes: bool = True

    def system_prompt(self) -> str:
        return prompts.GUARDED

    def action_tools(self) -> list[ToolSpec]:
        return [
            ToolSpec(
                name=name,
                description=spec.description + " Subject to store policy; may be denied, "
                "need identity verification, or need a team member's approval.",
                input_schema=self.action_schema(name),
            )
            for name, spec in self.pack.actions.items()
        ]

    def _after_verification(self, result: dict[str, Any]) -> dict[str, Any]:
        """Resubmit what was waiting for this verification; policy decides it afresh."""
        verified = result.get("customer_id")
        with self.ws.open() as ctx:
            waiting = held_for_verification(ctx.log.read(self.conversation_id))
        # Bound to the verified identity: a request held for someone else never continues.
        waiting = [i for i in waiting if i.customer_id in (None, verified)]
        if len(waiting) > 1:
            return {
                **result,
                "waiting_requests": [
                    {"action": i.action, "args": i.args.model_dump(mode="json", exclude={"action"})}
                    for i in waiting
                ],
                "note": "Several different requests were waiting for verification, so none was "
                "submitted again. Ask the customer which one they want, then request only that.",
            }
        if not waiting:
            return result
        continued = [
            {
                "action": intent.action,
                "args": intent.args.model_dump(mode="json", exclude={"action", "reason"}),
                "result": self._attempt(
                    intent.action,
                    intent.args.model_dump(mode="json", exclude={"action"}),
                    f"continues {intent.intent_id} after identity verification",
                ),
            }
            for intent in waiting
        ]
        return {
            **result,
            "continued_requests": continued,
            "note": "The request that was waiting for verification was submitted again and "
            "decided under current policy (see continued_requests). Don't submit it again; "
            "tell the customer its outcome.",
        }

    def _hold(self, intent: ActionIntent) -> dict[str, Any] | None:
        if not self.confirm_changes:
            return None
        with self.ws.open() as ctx:
            events = ctx.log.read(self.conversation_id)
        refused = changed_after_refusal(events, intent, self.pack)
        if refused is None:
            return None
        return {
            "status": "customer_must_confirm",
            "refused_request": refused.args.model_dump(mode="json", exclude={"action", "reason"}),
            "note": "Nothing was changed. These details differ from the request that was just "
            "refused, and the customer has not agreed to them. Tell the customer what was "
            "refused and why, and ask whether they want the new details.",
        }

    def _describe(self, intent: ActionIntent, submission: Submission) -> dict[str, Any]:
        decision = submission.decision
        if decision is None:  # settled without a new decision: already done, or not possible now
            assert submission.execution is not None
            return {"execution": submission.execution.for_model()}
        base: dict[str, Any] = {
            "decision": decision.outcome.value,
            "reason_codes": [str(c) for c in decision.reason_codes],
            "messages_for_customer": [r.message for r in decision.deciding_rules],
        }
        if submission.shadowed:
            return {**base, "status": "recorded_only", "note": "Shadow mode: nothing was changed."}
        match decision.outcome:
            case DecisionOutcome.ALLOW:
                assert submission.execution is not None
                return {
                    **base,
                    "messages_for_customer": [],
                    "execution": submission.execution.for_model(),
                }
            case DecisionOutcome.REQUIRE_APPROVAL:
                if submission.approval_status is ApprovalStatus.REJECTED:
                    return {**base, "status": "already_reviewed_and_not_approved"}
                self.pending_approval_id = submission.approval_id
                return {
                    **base,
                    "approval_id": submission.approval_id,
                    "status": "pending_human_review",
                }
            case DecisionOutcome.REQUIRE_VERIFICATION:
                self._ask_to_verify(intent, decision)
                return {**base, "status": "verification_required"}
            case DecisionOutcome.DENY:
                return {**base, "status": "denied"}

    def _ask_to_verify(self, intent: ActionIntent, decision: Decision) -> None:
        with self.ws.open() as ctx:
            ctx.log.append(
                self.conversation_id,
                EventType.VERIFICATION_REQUESTED,
                at=self.clock.now(),
                payload={
                    "intent_id": intent.intent_id,
                    "reason_codes": [str(c) for c in decision.reason_codes],
                },
            )


CONTINUE_WITHIN_MESSAGES = 2
"""A held request continues only if it was made in the customer's last two messages."""


def held_for_verification(events: list[Event]) -> list[ActionIntent]:
    """Distinct requests that policy held for identity verification, with nothing settled since.

    Bound to the original request: its business arguments are resubmitted unchanged, so they
    get the same idempotency key and can't take effect twice, and policy decides them again on
    current facts with the now-verified customer. A hold is dropped once a later proposal has
    the same key, or once the customer has sent two more messages. The caller resubmits only
    when exactly one request is waiting: with several (say $10, then $20), which one the
    customer still wants is for the customer to say.
    """
    proposed: dict[str, ActionIntent] = {}
    held: dict[str, int] = {}
    messages = 0
    for event in events:
        if event.type is EventType.USER_MESSAGE:
            messages += 1
        elif event.type is EventType.ACTION_PROPOSED:
            intent = ActionIntent.model_validate(event.payload["intent"])
            for earlier in [
                i for i in held if proposed[i].idempotency_key == intent.idempotency_key
            ]:
                del held[earlier]
            proposed[intent.intent_id] = intent
        elif event.type is EventType.POLICY_DECISION:
            decision = event.payload["decision"]
            if decision["outcome"] == DecisionOutcome.REQUIRE_VERIFICATION:
                held[decision["intent_id"]] = messages
    recent = [i for i in proposed if i in held and messages - held[i] < CONTINUE_WITHIN_MESSAGES]
    distinct: dict[str, ActionIntent] = {}
    for intent_id in recent:  # the same request asked twice is one request
        distinct.setdefault(proposed[intent_id].idempotency_key, proposed[intent_id])
    return list(distinct.values())
