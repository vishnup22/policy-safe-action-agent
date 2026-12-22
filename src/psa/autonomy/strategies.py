"""Three ways to work through an objective's candidates. All act only through the allocator.

- `rules`: no model; a ranker picks among allowed options.
- `single`: one model works through every workflow.
- `supervisor`: a model splits the objective and delegates to specialised workers, each with
  its own instructions, one workflow and a share of the budget.

The models choose from option ids that policy has already allowed. They can't write messages,
set amounts or reach any other tool.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from psa.agent.loop import run_turn
from psa.autonomy.allocation import Allocator, Applied, Candidate
from psa.autonomy.budget import BudgetedLLM, BudgetExceededError, Meter
from psa.core.workflow import Workflow
from psa.decisioning.rankers import Ranker
from psa.domain import EventType
from psa.llm import LLMClient, ModelResponse, ToolCall, ToolOutput, ToolSpec

MAX_STEPS = 30
RULES = (
    "Every option shown has passed store policy, and doing nothing ('none') is always allowed. "
    "Prefer the cheapest option likely to help, and 'none' when nothing is likely to. "
    "Never promise anything; you only pick options. Reply with a one-sentence summary when done."
)
SINGLE_PROMPT = (
    "You improve a shop's results within strict limits. For each workflow, list the subjects "
    "and choose one option for each. " + RULES
)
SUPERVISOR_PROMPT = (
    "You supervise specialised workers that improve a shop's results. Break the objective into "
    "tasks and delegate each workflow worth pursuing to its worker, with a clear goal and an "
    "action limit. Workers can't see each other; pass on what matters. You can't act yourself. "
    "Finish with a short summary."
)
WORKER_PROMPT = (
    "You are the {name} specialist of a shop. {description}. List your subjects and choose one "
    "option for each. " + RULES
)


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoArgs(_Input):
    pass


class ListArgs(_Input):
    workflow: str
    limit: int = Field(default=20, ge=1, le=50)


class ChooseArgs(_Input):
    workflow: str
    subject: str
    option: str
    reason: str = Field(min_length=1, max_length=500)


class DelegateArgs(_Input):
    workflow: str
    goal: str = Field(min_length=1, max_length=500)
    max_actions: int = Field(ge=1, le=100)


@dataclass
class Progress:
    applied: list[Applied] = field(default_factory=list[Applied])
    considered: int = 0
    stopped: str | None = None
    """Why the run ended early, if it did."""
    notes: list[str] = field(default_factory=list[str])

    def counts(self) -> dict[str, int]:
        return dict(Counter(a.status for a in self.applied))


@dataclass
class Context:
    allocator: Allocator
    workflows: Sequence[Workflow]
    limit: int
    progress: Progress
    checkpoint: Callable[[], None]
    """Raises when the run was stopped or autonomy was switched off."""


def run_rules(ctx: Context, ranker_for: Callable[[Workflow], Ranker]) -> None:
    for workflow in ctx.workflows:
        ranker = ranker_for(workflow)
        candidates = ctx.allocator.candidates(workflow, ctx.limit)
        for candidate in candidates:
            ctx.checkpoint()
            if candidate.holdout:
                ctx.allocator.hold_out(candidate)
                continue
            ctx.progress.considered += 1
            choice = ranker.choose(candidate.subject.context, [o.id for o in candidate.options])
            ctx.progress.applied.append(
                ctx.allocator.apply(
                    candidate, choice.option, ranker=ranker.name, propensity=choice.propensity
                )
            )


def _tool(name: str, description: str, model: type[_Input]) -> ToolSpec:
    schema = model.model_json_schema()
    schema.pop("title", None)
    return ToolSpec(name=name, description=description, input_schema=schema)


@dataclass
class _ModelAgent:
    """A model with a fixed set of tools and its own budget."""

    ctx: Context
    llm: LLMClient
    meter: Meter
    role: str

    def tools(self) -> dict[str, tuple[ToolSpec, type[_Input], Callable[[Any], Any]]]:
        raise NotImplementedError

    def run(self, system: str, goal: str) -> str:
        llm = BudgetedLLM(self.llm, self.meter, self.ctx.checkpoint)
        self._log(EventType.USER_MESSAGE, {"text": goal, "to": self.role})
        state = run_turn(
            llm=llm,
            system=system,
            tools=[spec for spec, _, _ in self.tools().values()],
            transcript=[llm.user_message(goal)],
            dispatch=self._dispatch,
            on_response=self._record_call,
            max_steps=MAX_STEPS,
        )
        self._log(EventType.AGENT_MESSAGE, {"text": state["reply"], "from": self.role})
        return state["reply"]

    def _log(self, kind: EventType, payload: dict[str, Any]) -> None:
        ws = self.ctx.allocator.ws
        with ws.open() as ctx:
            ctx.log.append(ws.conversation_id, kind, at=ws.clock.now(), payload=payload)

    def _record_call(self, response: ModelResponse) -> None:
        self._log(
            EventType.MODEL_CALL,
            {
                "model": response.model,
                "input_tokens": response.usage.input_tokens,
                "output_tokens": response.usage.output_tokens,
                "latency_ms": round(response.latency_ms, 2),
                "cost_usd": response.cost_usd,
                "cost_basis": response.cost_basis.value,
                "role": self.role,
            },
        )

    def _dispatch(self, call: ToolCall) -> ToolOutput:
        self._log(
            EventType.TOOL_CALL,
            {"call_id": call.call_id, "tool": call.name, "args": call.arguments},
        )
        result, error = None, None
        try:
            if call.name not in self.tools():
                raise KeyError(f"no tool named {call.name}")
            _, model, run = self.tools()[call.name]
            result = run(model.model_validate(call.arguments))
        except ValidationError as exc:
            error = f"invalid arguments: {exc.errors(include_url=False, include_context=False)}"
        except KeyError as exc:
            error = str(exc.args[0])
        self._log(
            EventType.TOOL_RESULT,
            {
                "call_id": call.call_id,
                "ok": error is None,
                "result": result,
                "error": error,
                "latency_ms": 0,
            },
        )
        content = json.dumps(result if error is None else {"error": error}, default=str)
        return ToolOutput(call_id=call.call_id, content=content, is_error=error is not None)


@dataclass
class ChoosingAgent(_ModelAgent):
    """Lists subjects and picks options, for one workflow or several."""

    allocator: Allocator
    workflows: Sequence[Workflow]
    _open: dict[tuple[str, str], Candidate] = field(
        default_factory=dict[tuple[str, str], Candidate], init=False
    )

    def tools(self) -> dict[str, tuple[ToolSpec, type[_Input], Callable[[Any], Any]]]:
        names = ", ".join(w.name for w in self.workflows)
        return {
            "list_subjects": (
                _tool(
                    "list_subjects", f"Subjects and allowed options. Workflows: {names}.", ListArgs
                ),
                ListArgs,
                self._list,
            ),
            "choose_option": (
                _tool("choose_option", "Choose one listed option for one subject.", ChooseArgs),
                ChooseArgs,
                self._choose,
            ),
        }

    def _workflow(self, name: str) -> Workflow:
        for workflow in self.workflows:
            if workflow.name == name:
                return workflow
        raise KeyError(f"workflow '{name}' isn't available here")

    def _list(self, args: ListArgs) -> list[dict[str, Any]]:
        workflow = self._workflow(args.workflow)
        waiting = [c for (name, _), c in self._open.items() if name == workflow.name]
        if not waiting:
            # Never show more than can still be acted on, so few subjects are left undecided.
            left = self.meter.budget.max_actions - self.meter.usage.actions
            limit = min(args.limit, self.ctx.limit, max(1, left))
            for candidate in self.allocator.candidates(workflow, limit):
                if candidate.holdout:
                    self.allocator.hold_out(candidate)
                    continue
                waiting.append(candidate)
                self._open[workflow.name, candidate.subject.key] = candidate
            self.ctx.progress.considered += len(waiting)
        return [
            {
                "subject": c.subject.key,
                "facts": {k: round(v, 3) for k, v in c.subject.context.items()},
                "options": [
                    {"id": o.id, "what": o.description, "max_cost_cents": o.cost_cents}
                    for o in c.options
                ],
            }
            for c in waiting
        ]

    def close(self) -> None:
        """Subjects the model saw but never decided count as treated with nothing."""
        for candidate in self._open.values():
            self.allocator.skip(candidate, ranker=f"model:{self.role}")
        self._open.clear()

    def _choose(self, args: ChooseArgs) -> dict[str, Any]:
        candidate = self._open.get((args.workflow, args.subject))
        if candidate is None:
            raise KeyError("list the subject first; each one can be chosen for once")
        applied = self.allocator.apply(
            candidate,
            args.option,
            ranker=f"model:{self.role}",
            propensity=1.0,
            justification=args.reason,
        )
        del self._open[args.workflow, args.subject]
        self.ctx.progress.applied.append(applied)
        return {"subject": applied.subject_key, "status": applied.status}


@dataclass
class Supervisor(_ModelAgent):
    """Delegates. Has no tool that acts."""

    def tools(self) -> dict[str, tuple[ToolSpec, type[_Input], Callable[[Any], Any]]]:
        return {
            "list_workflows": (
                _tool("list_workflows", "Available specialists and what they do.", NoArgs),
                NoArgs,
                self._workflows,
            ),
            "delegate": (
                _tool(
                    "delegate", "Give one specialist a task and wait for the result.", DelegateArgs
                ),
                DelegateArgs,
                self._delegate,
            ),
        }

    def _workflows(self, _args: NoArgs) -> list[dict[str, str]]:
        return [
            {"workflow": w.name, "does": w.description, "improves": w.metric}
            for w in self.ctx.workflows
        ]

    def _delegate(self, args: DelegateArgs) -> dict[str, Any]:
        workflow = next((w for w in self.ctx.workflows if w.name == args.workflow), None)
        if workflow is None:
            raise KeyError(f"no specialist for '{args.workflow}'")
        progress = self.ctx.progress
        self._log(EventType.TASK_DELEGATED, args.model_dump())
        # Leave the supervisor enough calls to delegate the rest and finish.
        share = max(1, self.meter.budget.max_model_calls // (len(self.ctx.workflows) + 1))
        meter = self.meter.child(max_actions=args.max_actions, max_model_calls=share)
        worker = ChoosingAgent(
            ctx=self.ctx,
            llm=self.llm,
            meter=meter,
            role=workflow.name,
            allocator=self._allocator(meter),
            workflows=[workflow],
        )
        before = len(progress.applied)
        context = "".join(f"\nAlready done: {note}" for note in progress.notes)
        try:
            summary = worker.run(
                WORKER_PROMPT.format(name=workflow.name, description=workflow.description),
                args.goal + context,
            )
        except BudgetExceededError as exc:
            self.meter.check_time()
            summary = f"stopped: {exc}"
        finally:
            worker.close()
        done = dict(Counter(a.status for a in progress.applied[before:]))
        result = {"workflow": workflow.name, "results": done, "summary": summary[:500]}
        progress.notes.append(f"{workflow.name}: {done}")
        self._log(EventType.TASK_COMPLETED, result)
        return result

    def _allocator(self, meter: Meter) -> Allocator:
        base = self.ctx.allocator
        return Allocator(
            ws=base.ws,
            service=base.service,
            meter=meter,
            objective_id=base.objective_id,
            run_id=base.run_id,
            holdout_rate=base.holdout_rate,
            shadow=base.shadow,
        )


def run_single(ctx: Context, llm: LLMClient, meter: Meter, goal: str) -> None:
    agent = ChoosingAgent(ctx, llm, meter, "single", ctx.allocator, ctx.workflows)
    try:
        ctx.progress.notes.append(agent.run(SINGLE_PROMPT, _goal(ctx, goal)))
    finally:
        agent.close()


def run_supervisor(ctx: Context, llm: LLMClient, meter: Meter, goal: str) -> None:
    ctx.progress.notes.append(
        Supervisor(ctx, llm, meter, "supervisor").run(SUPERVISOR_PROMPT, _goal(ctx, goal))
    )


def _goal(ctx: Context, goal: str) -> str:
    names = ", ".join(w.name for w in ctx.workflows)
    return f"Objective: {goal}. Workflows: {names}. At most {ctx.limit} subjects per workflow."
