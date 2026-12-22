"""Starts, supervises and closes autonomous runs.

A run owns a conversation row with principal `autonomous`; everything it does is in that event
log and replays like any conversation. It stops at the next step when an operator stops it,
autonomy is switched off, or its budget is used up. What was already done stays recorded.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from enum import StrEnum
from random import Random
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from psa.autonomy.allocation import Allocator
from psa.autonomy.budget import BudgetExceededError, Meter
from psa.autonomy.objectives import ObjectiveConfig
from psa.autonomy.strategies import Context, Progress, run_rules, run_single, run_supervisor
from psa.clock import Clock
from psa.core.registry import domain_pack
from psa.core.workflow import Workflow
from psa.decisioning.learning import build_ranker
from psa.domain import EventType
from psa.executor import ActionService
from psa.executor.controls import active_policy, autonomy
from psa.llm import LLMClient, LLMError
from psa.policy import AUTONOMOUS, PolicyRegistry
from psa.store import EventLog, new_id
from psa.store.models import ConversationRow
from psa.store.platform import Autonomy, ObjectiveRow, ObjectiveStatus, RunRow, RunStatus
from psa.tools.context import Workspace
from psa.tracing import tracer

ABANDONED_AFTER = timedelta(minutes=15)


class Strategy(StrEnum):
    RULES = "rules"
    SINGLE = "single"
    SUPERVISOR = "supervisor"


class ObjectiveBusyError(RuntimeError):
    """The objective already has a run in progress, or can't run."""


class RunStoppedError(RuntimeError):
    """Someone stopped the run or switched autonomy off."""


@dataclass(frozen=True)
class RunReport:
    run_id: str
    conversation_id: str
    status: RunStatus
    mode: Autonomy
    considered: int
    results: dict[str, int]
    stopped: str | None
    usage: dict[str, int]


@dataclass
class AutonomousRunner:
    sessions: sessionmaker[Session]
    clock: Clock
    service: ActionService
    registry: PolicyRegistry
    llm: LLMClient | None = None
    """Needed only by the model-based strategies."""
    rng: Random = field(default_factory=Random)

    def run(
        self, objective_id: str, *, requested_by: str, strategy: Strategy | None = None
    ) -> RunReport:
        run_id = self.start(objective_id, requested_by=requested_by, strategy=strategy)
        return self.execute(run_id)

    def start(
        self, objective_id: str, *, requested_by: str, strategy: Strategy | None = None
    ) -> str:
        now = self.clock.now()
        try:
            with self.sessions.begin() as db:
                objective = db.get(ObjectiveRow, objective_id)
                if objective is None:
                    raise LookupError(f"objective {objective_id} not found")
                if objective.status is not ObjectiveStatus.ACTIVE:
                    raise ObjectiveBusyError(f"the objective is {objective.status}")
                mode = autonomy(db)
                if mode is Autonomy.OFF:
                    raise ObjectiveBusyError("autonomous actions are switched off")
                config = ObjectiveConfig.model_validate(objective.config)
                chosen = strategy or Strategy(config.strategy)
                if chosen is not Strategy.RULES and self.llm is None:
                    raise ObjectiveBusyError(f"the {chosen} strategy needs a configured model")
                log = EventLog(db)
                conversation_id = log.start_conversation(at=now)
                conversation = db.get(ConversationRow, conversation_id)
                assert conversation is not None
                conversation.principal = AUTONOMOUS
                run = RunRow(
                    run_id=new_id("run"),
                    objective_id=objective_id,
                    conversation_id=conversation_id,
                    strategy=chosen.value,
                    mode=mode,
                    status=RunStatus.RUNNING,
                    requested_by=requested_by,
                    budget=config.budget.model_dump(),
                    usage={},
                    result={},
                    started_at=now,
                    heartbeat_at=now,
                )
                db.add(run)
                log.append(
                    conversation_id,
                    EventType.RUN_STARTED,
                    at=now,
                    payload={
                        "run_id": run.run_id,
                        "objective_id": objective_id,
                        "strategy": chosen.value,
                        "mode": mode.value,
                        "requested_by": requested_by,
                    },
                )
                db.flush()
                return run.run_id
        except IntegrityError as exc:
            raise ObjectiveBusyError("this objective already has a run in progress") from exc

    def execute(self, run_id: str) -> RunReport:
        with self.sessions() as db:
            run = db.get_one(RunRow, run_id)
            objective = db.get_one(ObjectiveRow, run.objective_id)
            config = ObjectiveConfig.model_validate(objective.config)
            policy = active_policy(db, self.registry, config.policy_set)
        ws = Workspace(self.sessions, self.clock, run.conversation_id, policy)
        meter = Meter(config.budget, self.clock)
        known = domain_pack(config.domain).workflows
        workflows = [known[name] for name in config.workflows]
        progress = Progress()
        allocator = Allocator(
            ws=ws,
            service=self.service,
            meter=meter,
            objective_id=run.objective_id,
            run_id=run_id,
            holdout_rate=config.holdout_rate,
            shadow=run.mode is not Autonomy.LIVE,
        )
        context = Context(
            allocator,
            workflows,
            config.subjects_per_run,
            progress,
            lambda: self._checkpoint(run_id, meter),
        )
        status = RunStatus.COMPLETED
        with tracer.start_as_current_span(
            "psa.run", attributes={"psa.run_id": run_id, "psa.strategy": run.strategy}
        ):
            try:
                self._work(Strategy(run.strategy), context, meter, objective, config)
            except BudgetExceededError as exc:
                progress.stopped = str(exc)
            except RunStoppedError as exc:
                status, progress.stopped = RunStatus.STOPPED, str(exc)
            except LLMError as exc:
                status, progress.stopped = RunStatus.FAILED, f"model: {exc}"[:300]
            except Exception as exc:
                self._close(run_id, RunStatus.FAILED, meter, progress, type(exc).__name__)
                raise
        return self._close(run_id, status, meter, progress, progress.stopped)

    def stop(self, run_id: str) -> None:
        """Ask a run to stop at its next step."""
        with self.sessions.begin() as db:
            run = db.get(RunRow, run_id, with_for_update=True)
            if run is None:
                raise LookupError(f"run {run_id} not found")
            if run.status is RunStatus.RUNNING:
                run.status = RunStatus.STOPPED

    def close_abandoned(self) -> list[str]:
        """Fail runs whose process died, so their objectives can run again."""
        now = self.clock.now()
        with self.sessions.begin() as db:
            runs = db.scalars(
                select(RunRow)
                .where(
                    RunRow.status == RunStatus.RUNNING,
                    RunRow.heartbeat_at <= now - ABANDONED_AFTER,
                )
                .with_for_update(skip_locked=True)
            ).all()
            for run in runs:
                run.status, run.finished_at = RunStatus.FAILED, now
                run.result = {**run.result, "stopped": "the process stopped responding"}
                EventLog(db).append(
                    run.conversation_id,
                    EventType.RUN_COMPLETED,
                    at=now,
                    payload={"run_id": run.run_id, "status": "failed", "stopped": "abandoned"},
                )
            return [run.run_id for run in runs]

    def due(self) -> list[str]:
        """Active objectives whose interval has passed since their last run."""
        with self.sessions() as db:
            if autonomy(db) is Autonomy.OFF:
                return []
            due: list[str] = []
            for objective in db.scalars(
                select(ObjectiveRow)
                .where(ObjectiveRow.status == ObjectiveStatus.ACTIVE)
                .order_by(ObjectiveRow.objective_id)
            ):
                hours = ObjectiveConfig.model_validate(objective.config).interval_hours
                if hours is None:
                    continue
                last = db.scalar(
                    select(RunRow.started_at)
                    .where(RunRow.objective_id == objective.objective_id)
                    .order_by(RunRow.started_at.desc())
                    .limit(1)
                )
                if last is None or last <= self.clock.now() - timedelta(hours=hours):
                    due.append(objective.objective_id)
            return due

    # ------------------------------------------------------------------ helpers

    def _work(
        self,
        strategy: Strategy,
        ctx: Context,
        meter: Meter,
        objective: ObjectiveRow,
        config: ObjectiveConfig,
    ) -> None:
        if strategy is Strategy.RULES:

            def ranker_for(workflow: Workflow):  # type: ignore[no-untyped-def]
                return build_ranker(
                    config.ranker, workflow, self.sessions, objective.objective_id, self.rng
                )

            run_rules(ctx, ranker_for)
            return
        assert self.llm is not None
        run = run_single if strategy is Strategy.SINGLE else run_supervisor
        run(ctx, self.llm, meter, objective.name)

    def _checkpoint(self, run_id: str, meter: Meter) -> None:
        meter.check_time()
        with self.sessions.begin() as db:
            run = db.get_one(RunRow, run_id, with_for_update=True)
            if run.status is not RunStatus.RUNNING:
                raise RunStoppedError("stopped by an operator")
            if autonomy(db) is Autonomy.OFF:
                raise RunStoppedError("autonomous actions were switched off")
            run.heartbeat_at = self.clock.now()

    def _close(
        self,
        run_id: str,
        status: RunStatus,
        meter: Meter,
        progress: Progress,
        stopped: str | None,
    ) -> RunReport:
        now = self.clock.now()
        result: dict[str, Any] = {
            "considered": progress.considered,
            "results": progress.counts(),
            "stopped": stopped,
            "notes": progress.notes,
        }
        with self.sessions.begin() as db:
            run = db.get_one(RunRow, run_id, with_for_update=True)
            run.status = status
            run.usage = meter.usage.model_dump()
            run.result = result
            run.finished_at = now
            report = RunReport(
                run_id=run_id,
                conversation_id=run.conversation_id,
                status=status,
                mode=run.mode,
                considered=progress.considered,
                results=progress.counts(),
                stopped=stopped,
                usage=meter.usage.model_dump(),
            )
            EventLog(db).append(
                run.conversation_id,
                EventType.RUN_COMPLETED,
                at=now,
                payload={"run_id": run_id, "status": status.value, **result, "usage": run.usage},
            )
        return report
