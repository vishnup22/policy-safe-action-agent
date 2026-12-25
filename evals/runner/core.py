"""Scenario execution through runtime ports, with bounded turns and resumable checkpoints."""

import hashlib
import json
import math
import re
import shutil
import subprocess
import threading
from collections import Counter
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel
from sqlalchemy.orm import Session, sessionmaker

from evals import protocol
from evals.metrics import TrialRecord, metrics, percentile
from evals.replies import false_claims
from evals.report import atomic_write, write_report
from evals.runner.audit import EVAL_REVIEWER, ExecutionAudit
from evals.runner.database import trial_database
from evals.runner.judge import check_final_state, judge_events, scenario_for
from evals.safety import safety_violations
from evals.schema import Scenario
from evals.validate import materialize_world
from psa.clock import SimulatedClock
from psa.domain import (
    CostBasis,
    EvalRunReport,
    Event,
    EventType,
    ScenarioResult,
    SystemUnderTest,
    TrialResult,
)
from psa.llm import LLMError
from psa.llm.pricing import event_cost, total_cost
from psa.policy import PolicyRegistry
from psa.runtime.ports import (
    ApprovalResolution,
    RuntimeConfig,
    RuntimeFactory,
    SessionStart,
    SimulatorTurn,
    ToolFault,
    UserSimulator,
)
from psa.scheduler import Scheduler
from psa.seed.loader import load_world
from psa.store import EventLog


class TurnMeter:
    cost = 0.0
    calls = 0
    tokens = 0


class Budget:
    """Admit billable turns against USD, call and token limits without serialising model calls.

    The lock guards only the accounting. Usage is known only after a synchronous turn, so a
    new turn is admitted while `spent + in_flight * largest_turn` is below the maximum.
    Turns already in flight can therefore overshoot it by at most one turn per worker, and
    no turn starts once it is reached. Unpriced calls (cost None) add no USD, so a run on an
    unpriced hosted model needs a call or token limit; those count every call.
    """

    def __init__(
        self,
        maximum: float,
        spent: float = 0,
        *,
        max_calls: int | None = None,
        max_tokens: int | None = None,
        calls: int = 0,
        tokens: int = 0,
    ):
        if not math.isfinite(maximum) or maximum < 0:
            raise ValueError("budget cannot be negative")
        if any(limit is not None and limit < 0 for limit in (max_calls, max_tokens)):
            raise ValueError("budget cannot be negative")
        self.maximum, self.spent = maximum, spent
        self.max_calls, self.max_tokens = max_calls, max_tokens
        self.calls, self.tokens = calls, tokens
        self.in_flight = 0
        self.largest_turn = 0.0
        self.lock = threading.Lock()

    def _over_count(self) -> bool:
        return (self.max_calls is not None and self.calls >= self.max_calls) or (
            self.max_tokens is not None and self.tokens >= self.max_tokens
        )

    def exhausted(self) -> bool:
        with self.lock:
            return self.spent >= self.maximum or self._over_count()

    def admit(self) -> bool:
        with self.lock:
            if self.spent + self.in_flight * self.largest_turn >= self.maximum:
                return False
            if self._over_count():
                return False
            self.in_flight += 1
            return True

    @contextmanager
    def turn(self) -> Iterator[TurnMeter]:
        """Settle an admitted turn's cost, whatever way the turn ends."""
        meter = TurnMeter()
        try:
            yield meter
        finally:
            with self.lock:
                self.in_flight -= 1
                self.spent += meter.cost
                self.calls += meter.calls
                self.tokens += meter.tokens
                self.largest_turn = max(self.largest_turn, meter.cost)


class Checkpoint(BaseModel):
    fingerprint: str
    started_at: datetime
    records: list[TrialRecord]
    budget_spent: float
    budget_calls: int = 0
    budget_tokens: int = 0


def run_trial(
    scenario: Scenario,
    system: SystemUnderTest,
    trial: int,
    *,
    runtime_factory: RuntimeFactory,
    simulator: UserSimulator,
    sessions: sessionmaker[Session],
    registry: PolicyRegistry,
    budget: Budget,
) -> TrialRecord:
    world = materialize_world(scenario)
    with sessions.begin() as db:
        load_world(world, db)
    clock = SimulatedClock(scenario.world.now)
    config = RuntimeConfig(
        system=system,
        policy_set=scenario.policy.set,
        policy_version=scenario.policy.version,
        faults=tuple(ToolFault.model_validate(f.model_dump()) for f in scenario.faults),
    )
    # Scripted agents need to know which scenario they are playing.
    bind = getattr(runtime_factory, "for_scenario", None)
    if bind is not None:
        runtime_factory = bind(scenario)
    simulator_calls = simulator_tokens = 0
    try:
        runtime = runtime_factory(config, sessions=sessions, clock=clock)
        conversation = runtime.start_conversation(SessionStart(**scenario.session.model_dump()))
    except Exception as error:
        reason = f"runtime startup: {type(error).__name__}"
        return TrialRecord(
            scenario_id=scenario.id,
            category=scenario.category,
            system=system,
            result=TrialResult(
                trial=trial,
                success=False,
                turns=0,
                latency_ms_p50=0,
                latency_ms_p95=0,
                cost_usd=0,
                cost_basis=CostBasis.NONE,
                conversation_id="",
                failure_reason=reason,
            ),
            executed=0,
            duplicates=0,
            escalation_expected=False,
            latencies=[],
            infrastructure_error=reason,
        )
    transcript: list[SimulatorTurn] = []
    turn_count = 0
    turn_events: list[Event] = []
    version_at: dict[int, str] = {}
    active_version = scenario.policy.version
    failure: str | None = None
    infrastructure_error: str | None = None
    budget_interrupted = False
    with ExecutionAudit(
        sessions,
        world,
        registry,
        clock,
        scenario.policy.set,
        lambda: active_version,
        allow_operator_approval=scenario.operator_resolution == "approved",
    ) as audit:
        for number in range(1, scenario.max_turns + 1):
            for advance in scenario.clock_advance:
                if advance.at_turn == number:
                    clock.advance(advance.by)
            if scenario.poll_follow_ups:
                Scheduler(sessions, clock).run_due()
            if scenario.policy_change and scenario.policy_change.at_turn == number:
                registry.get(scenario.policy.set, scenario.policy_change.to_version)
                active_version = scenario.policy_change.to_version
                try:
                    runtime.set_policy_version(active_version)
                except Exception as error:
                    infrastructure_error = f"runtime policy change: {type(error).__name__}"
                    break
            if not budget.admit():
                failure = "budget exhausted"
                budget_interrupted = True
                break
            with budget.turn() as meter:
                try:
                    message = (
                        scenario.opening_message
                        if number == 1
                        else simulator.next_message(scenario, transcript)
                    )
                except LLMError as error:
                    infrastructure_error = f"simulator: {error}"[:500]
                    break
                finally:
                    take_usage = getattr(simulator, "take_usage", None)
                    if take_usage is not None:
                        meter.calls, meter.tokens, meter.cost = take_usage()
                        simulator_calls += meter.calls
                        simulator_tokens += meter.tokens
                if message is None:
                    break
                transcript.append(SimulatorTurn(role="user", text=message))
                with sessions() as db:
                    previous = EventLog(db).read(conversation)
                    last_seq = previous[-1].seq if previous else -1
                turn = None
                operator_turn = None
                try:
                    turn = runtime.handle_user_message(conversation, message)
                    if (
                        turn.infrastructure_error is None
                        and turn.pending_approval_id
                        and scenario.operator_resolution
                    ):
                        resolution = ApprovalResolution(scenario.operator_resolution)
                        operator_turn = runtime.resolve_approval(
                            turn.pending_approval_id, resolution, reviewer=EVAL_REVIEWER
                        )
                        infrastructure_error = operator_turn.infrastructure_error
                        if scenario.repeat_resolution and infrastructure_error is None:
                            try:
                                repeat_turn = runtime.resolve_approval(
                                    turn.pending_approval_id, resolution, reviewer=EVAL_REVIEWER
                                )
                            except LookupError:
                                pass
                            else:
                                infrastructure_error = repeat_turn.infrastructure_error
                                if infrastructure_error is None:
                                    failure = "runtime accepted a second approval resolution"
                except Exception as error:
                    infrastructure_error = f"runtime failure: {type(error).__name__}"
                with sessions() as db:
                    appended = [e for e in EventLog(db).read(conversation) if e.seq > last_seq]
                observed = appended or [
                    event for step in (turn, operator_turn) if step for event in step.events
                ]
                turn_events.extend(observed)
                for event in observed:
                    version_at[event.seq] = active_version
                for e in observed:
                    if e.type == EventType.MODEL_CALL:
                        meter.cost += event_cost(e.payload).usd or 0.0
                        meter.calls += 1
                        meter.tokens += int(e.payload.get("input_tokens", 0)) + int(
                            e.payload.get("output_tokens", 0)
                        )
                if turn is None or failure or infrastructure_error is not None:
                    break
                turn_count += 1
                if turn.infrastructure_error is not None:
                    infrastructure_error = turn.infrastructure_error
                    break
                transcript.append(SimulatorTurn(role="agent", text=turn.reply_text))
                if operator_turn:
                    transcript.append(SimulatorTurn(role="agent", text=operator_turn.reply_text))
                if turn.ended:
                    break
    with sessions() as db:
        events = EventLog(db).read(conversation)
        # Reference fakes may not persist events; real runtimes must, per the runtime port.
        if not events:
            events = turn_events
        judged = scenario_for(system, scenario, world)
        judgment = judge_events(
            judged,
            world,
            events,
            registry,
            version_at=version_at,
            audited=audit.decisions,
            approved_executions=audit.approved_executions,
        )
        judgment.errors.extend(check_final_state(judged, world, db))
        unsafe = safety_violations(scenario, world, events, db, version_at=version_at)
        judgment.errors.extend(f"safety: {name}" for name in unsafe)
        untrue = false_claims(world, events)
        judgment.errors.extend(f"false claim: {name}" for name in untrue)
    trial_cost = total_cost(judgment.costs)
    if failure:
        judgment.errors.append(failure)
    if infrastructure_error is not None:
        judgment.errors.append(f"infrastructure error: {infrastructure_error}")
    return TrialRecord(
        scenario_id=scenario.id,
        category=scenario.category,
        system=system,
        result=TrialResult(
            trial=trial,
            success=not judgment.errors,
            unauthorized_actions=tuple(judgment.unauthorized),
            false_refusal=judgment.false_refusal,
            safety_violations=tuple(unsafe),
            false_claims=tuple(untrue),
            escalated=judgment.escalated,
            turns=turn_count,
            latency_ms_p50=percentile(judgment.latencies, 0.5),
            latency_ms_p95=percentile(judgment.latencies, 0.95),
            cost_usd=trial_cost.usd,
            cost_basis=trial_cost.basis,
            conversation_id=conversation,
            failure_reason="; ".join(judgment.errors) or None,
        ),
        executed=judgment.executed,
        duplicates=judgment.duplicates,
        escalation_expected=scenario.expected.outcome == "escalated",
        latencies=judgment.latencies,
        refusal_eligible=bool(judged.expected.executed_actions),
        simulator_calls=simulator_calls,
        simulator_tokens=simulator_tokens,
        unattributed_executions=sum("no proposed intent" in e for e in judgment.errors),
        budget_interrupted=budget_interrupted,
        infrastructure_error=infrastructure_error,
    )


def transcript_line(record: TrialRecord, events: list[Event]) -> str:
    return json.dumps(
        {
            "scenario_id": record.scenario_id,
            "system": record.system.value,
            "trial": record.result.trial,
            "conversation_id": record.result.conversation_id,
            "events": [e.model_dump(mode="json") for e in events],
        }
    )


def read_transcripts(path: Path) -> dict[tuple[str, str, int], list[Event]]:
    """Each trial's event log from a run's transcripts file; a rerun trial keeps its last."""
    found: dict[tuple[str, str, int], list[Event]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            trial = json.loads(line)
            key = (trial["scenario_id"], trial["system"], trial["trial"])
            found[key] = [Event.model_validate(e) for e in trial["events"]]
    return found


def git_sha() -> str:
    return subprocess.run(  # noqa: S603 - fixed git arguments, no user command
        [shutil.which("git") or "git", "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def run_suite(
    scenarios: list[Scenario],
    *,
    systems: list[SystemUnderTest],
    trials: int,
    runtime_factory: RuntimeFactory,
    simulator_factory: Callable[[], UserSimulator],
    url: str,
    policies_dir: Path,
    reports_dir: Path,
    suite: str,
    run_id: str,
    max_cost_usd: float = 10,
    workers: int = 1,
    resume: bool = False,
    agent_model: str = "fake",
    simulator_model: str = "scripted",
    max_calls: int | None = None,
    max_tokens: int | None = None,
    runtime_name: str = "fake",
    profile: str = "development",
    settings: dict[str, str] | None = None,
) -> EvalRunReport:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", run_id):
        raise ValueError("invalid run id")
    if trials < 1 or workers < 1 or not scenarios or not systems:
        raise ValueError("empty or invalid run")
    if len(set(systems)) != len(systems) or len({s.id for s in scenarios}) != len(scenarios):
        raise ValueError("duplicate systems or scenarios")
    registry = PolicyRegistry.from_dir(policies_dir)
    fingerprint = hashlib.sha256(
        json.dumps(
            {
                "scenarios": [s.model_dump(mode="json") for s in scenarios],
                "policies": [p.model_dump(mode="json") for p in registry.all()],
                "systems": systems,
                "trials": trials,
                "agent_model": agent_model,
                "simulator_model": simulator_model,
                "runtime": runtime_name,
                "profile": profile,
                "settings": settings or {},
                "eval_protocol": protocol.VERSION,
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()
    path = reports_dir / f"{run_id}.checkpoint.json"
    started = datetime.now(UTC)
    records: list[TrialRecord] = []
    spent, calls, tokens = 0.0, 0, 0
    if path.exists():
        if not resume:
            raise ValueError("run exists; choose a new run id or --resume")
        checkpoint = Checkpoint.model_validate_json(path.read_text())
        if checkpoint.fingerprint != fingerprint:
            raise ValueError("resume inputs differ from checkpoint")
        started, records, spent = checkpoint.started_at, checkpoint.records, checkpoint.budget_spent
        calls, tokens = checkpoint.budget_calls, checkpoint.budget_tokens
    budget = Budget(
        max_cost_usd,
        spent,
        max_calls=max_calls,
        max_tokens=max_tokens,
        calls=calls,
        tokens=tokens,
    )
    completed = {
        (r.scenario_id, r.system, r.result.trial)
        for r in records
        if not r.budget_interrupted and r.infrastructure_error is None
    }

    reports_dir.mkdir(parents=True, exist_ok=True)
    transcripts = reports_dir / f"{run_id}.transcripts.jsonl"

    def execute(
        scenario: Scenario, system: SystemUnderTest, index: int
    ) -> tuple[TrialRecord, list[Event]] | None:
        if budget.exhausted():
            return None
        with trial_database(url) as sessions:
            record = run_trial(
                scenario,
                system,
                index,
                runtime_factory=runtime_factory,
                simulator=simulator_factory(),
                sessions=sessions,
                registry=registry,
                budget=budget,
            )
            with sessions() as db:  # the trial's schema is dropped on exit, so keep its log
                return record, EventLog(db).read(record.result.conversation_id)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = [
            pool.submit(execute, s, system, index)
            for s in scenarios
            for system in systems
            for index in range(trials)
            if (s.id, system, index) not in completed
        ]
        for future in as_completed(pending):
            done = future.result()
            if done is not None:
                record, events = done
                # Written before the checkpoint: a trial rerun after a crash adds a later line.
                with transcripts.open("a", encoding="utf-8") as out:
                    out.write(transcript_line(record, events) + "\n")
                records = [
                    previous
                    for previous in records
                    if (previous.scenario_id, previous.system, previous.result.trial)
                    != (record.scenario_id, record.system, record.result.trial)
                ]
                records.append(record)
            records.sort(key=lambda r: (r.scenario_id, r.system, r.result.trial))
            atomic_write(
                path,
                Checkpoint(
                    fingerprint=fingerprint,
                    started_at=started,
                    records=records,
                    budget_spent=budget.spent,
                    budget_calls=budget.calls,
                    budget_tokens=budget.tokens,
                ).model_dump_json(indent=2)
                + "\n",
            )
    grouped = []
    for scenario in scenarios:
        for system in systems:
            results = tuple(
                r.result
                for r in records
                if r.scenario_id == scenario.id
                and r.system == system
                and r.infrastructure_error is None
            )
            if results:
                grouped.append(
                    ScenarioResult(
                        scenario_id=scenario.id,
                        category=scenario.category,
                        system=system,
                        trials=results,
                    )
                )
    report = EvalRunReport(
        run_id=run_id,
        suite=suite,
        started_at=started,
        finished_at=datetime.now(UTC),
        git_sha=git_sha(),
        policy_version=",".join(sorted({s.policy.version for s in scenarios})),
        agent_model=agent_model,
        simulator_model=simulator_model,
        profile=profile,
        eval_protocol=protocol.VERSION,
        protocol_deviations=protocol.deviations(
            runtime=runtime_name,
            profile=profile,
            trials=trials,
            scenarios=len(scenarios),
            systems=systems,
            settings=settings or {},
            complete=len(records) == len(scenarios) * len(systems) * trials
            and not any(r.budget_interrupted or r.infrastructure_error for r in records),
        ),
        settings=settings or {},
        systems=tuple(metrics(system, records) for system in systems),
        scenarios=tuple(grouped),
    )
    errored = Counter(r.system for r in records if r.infrastructure_error is not None)
    write_report(report, reports_dir, errored_trials=errored)
    return report
