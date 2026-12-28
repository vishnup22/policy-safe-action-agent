"""Autonomous runs stay inside policy, budgets and tenant controls, with and without a model."""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Sequence
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select, update

from psa.autonomy import (
    BudgetExceededError,
    Meter,
    ObjectiveBusyError,
    RunBudget,
    Strategy,
)
from psa.domain import EventType, SystemUnderTest
from psa.llm import LLMError, NativeMessage, ScriptedLLM, Step, ToolSpec
from psa.llm.scripted import last_tool_results
from psa.policy import AUTONOMOUS
from psa.policy.replay import replay_events
from psa.runtime.factory import build_runtime, default_registry
from psa.runtime.ports import ApprovalResolution, RuntimeConfig
from psa.store.models import ApprovalRow, ConversationRow, IdempotencyKeyRow
from psa.store.platform import Autonomy, ConsentRow, OfferRow, ProductRow, RunRow, RunStatus
from tests.agent.conftest import of_type
from tests.autonomy.helpers import Business, fresh_business
from tests.store.conftest import SchemaFactory

pytestmark = pytest.mark.db


@pytest.fixture
def business(schemas: SchemaFactory) -> Business:
    return fresh_business(schemas)


def test_a_rules_run_makes_offers_and_holds_out_a_share(business: Business) -> None:
    objective = business.objective("retention", holdout_rate=0.3)
    report = business.runner.run(objective, requested_by="test")
    assert report.status is RunStatus.COMPLETED
    rows = business.treatments(objective)
    held = [r for r in rows if r.holdout]
    treated = [r for r in rows if r.idempotency_key]
    assert held, treated
    # Exactly the subjects the assignment rule holds out (psa.autonomy.allocation._held_out).
    for row in rows:
        seed = f"{objective}|{row.subject_key}".encode()
        assert row.holdout is (int.from_bytes(hashlib.sha256(seed).digest()[:8]) / 2**64 < 0.3)
    assert {r.option for r in held} == {"none"}
    assert report.results["executed"] == len(treated) == len(business.messages.sent)
    with business.sessions() as db:
        consenting = set(db.scalars(select(ConsentRow.customer_id).where(ConsentRow.granted)))
        offers = db.scalars(select(OfferRow)).all()
    assert {o.customer_id for o in offers} <= consenting
    assert all("Reply STOP" in m.body for m in business.messages.sent.values())
    events = business.events(report.conversation_id)
    assert events[1].type is EventType.RUN_STARTED
    assert events[-1].type is EventType.RUN_COMPLETED


def test_decisions_of_a_run_replay_exactly(business: Business) -> None:
    report = business.runner.run(business.objective("retention"), requested_by="test")
    events = business.events(report.conversation_id)
    assert of_type(events, EventType.POLICY_DECISION)
    assert replay_events(report.conversation_id, events, default_registry()).ok


def test_later_runs_continue_and_never_treat_a_subject_twice(business: Business) -> None:
    objective = business.objective("retention", subjects_per_run=500)
    for _ in range(10):
        if not business.runner.run(objective, requested_by="test").stopped:
            break
    sent = dict(business.messages.sent)
    again = business.runner.run(objective, requested_by="test")
    assert (again.considered, business.messages.sent) == (0, sent)
    recipients = [m.recipient_id for m in sent.values()]
    assert len(recipients) == len(set(recipients)) > 11


def test_a_run_cut_short_holds_out_only_subjects_it_reached(business: Business) -> None:
    """Holding out customers nobody would have treated would bias the comparison."""
    objective = business.objective(
        "retention", subjects_per_run=500, holdout_rate=0.5, budget=RunBudget(max_actions=3)
    )
    report = business.runner.run(objective, requested_by="test")
    rows = business.treatments(objective)
    assert sum(1 for r in rows if r.idempotency_key) == 3
    assert report.stopped is not None
    assert len(rows) < 20


def test_shadow_mode_changes_nothing(business: Business) -> None:
    business.tenant(autonomy=Autonomy.SHADOW)
    objective = business.objective("retention")
    report = business.runner.run(objective, requested_by="test")
    assert report.results.keys() == {"shadowed"}
    assert (business.messages.sent, business.treatments(objective)) == ({}, [])
    assert of_type(business.events(report.conversation_id), EventType.ACTION_SHADOWED)


def test_autonomy_off_blocks_runs_and_stops_a_running_one(business: Business) -> None:
    objective = business.objective("retention")
    run = business.runner.start(objective, requested_by="test")
    business.tenant(autonomy=Autonomy.OFF)
    report = business.runner.execute(run)
    assert (report.status, report.results) == (RunStatus.STOPPED, {})
    with pytest.raises(ObjectiveBusyError, match="switched off"):
        business.runner.start(objective, requested_by="test")


def test_an_operator_can_stop_a_run(business: Business) -> None:
    run = business.runner.start(business.objective("retention"), requested_by="test")
    business.runner.stop(run)
    assert business.runner.execute(run).status is RunStatus.STOPPED
    assert business.messages.sent == {}


@pytest.mark.parametrize(
    ("budget", "most"),
    [(RunBudget(max_actions=3), 3), (RunBudget(max_cost_cents=0), 0)],
)
def test_budgets_end_a_run_cleanly(business: Business, budget: RunBudget, most: int) -> None:
    objective = business.objective("retention", budget=budget, holdout_rate=0)
    report = business.runner.run(objective, requested_by="test")
    assert report.status is RunStatus.COMPLETED
    assert report.stopped is not None
    assert "budget" in report.stopped
    assert len(business.messages.sent) == most


def test_one_run_per_objective_until_an_abandoned_one_is_closed(business: Business) -> None:
    objective = business.objective("retention")
    business.runner.start(objective, requested_by="test")
    with pytest.raises(ObjectiveBusyError, match="in progress"):
        business.runner.start(objective, requested_by="test")
    assert business.runner.close_abandoned() == []
    business.clock.advance(timedelta(minutes=15))
    assert len(business.runner.close_abandoned()) == 1
    assert business.runner.run(objective, requested_by="test").status is RunStatus.COMPLETED


def test_due_objectives(business: Business) -> None:
    business.objective("operations")
    daily = business.objective("retention", interval_hours=24)
    assert business.runner.due() == [daily]
    business.runner.run(daily, requested_by="worker")
    assert business.runner.due() == []
    business.clock.advance(timedelta(hours=24))
    assert business.runner.due() == [daily]


def test_price_changes_wait_for_a_person(business: Business) -> None:
    objective = business.objective("profitability", holdout_rate=0)
    report = business.runner.run(objective, requested_by="test")
    assert report.results.keys() == {"awaiting_approval"}
    with business.sessions() as db:
        approval = db.scalars(select(ApprovalRow).order_by(ApprovalRow.approval_id)).first()
        assert approval is not None
        args: Any = approval.intent["args"]
        before = db.scalars(select(ProductRow).where(ProductRow.sku == args["sku"])).one()
        assert before.price_cents < args["new_price_cents"]
    runtime = build_runtime(
        RuntimeConfig(system=SystemUnderTest.GUARDED, policy_version="2026.12.21-1"),
        sessions=business.sessions,
        clock=business.clock,
        llm=ScriptedLLM.from_steps([]),
        payments=None,
    )
    runtime.resolve_approval(approval.approval_id, ApprovalResolution.APPROVED, reviewer="manager")
    with business.sessions() as db:
        after = db.scalars(select(ProductRow).where(ProductRow.sku == args["sku"])).one()
    assert after.price_cents == args["new_price_cents"]


# ------------------------------------------------------------------ model-based strategies


def _choose_all(workflow: str, results: list[dict[str, Any]], option: str) -> Step:
    subjects = results[-1]["content"]
    calls = [
        (
            "choose_option",
            {"workflow": workflow, "subject": s["subject"], "option": option, "reason": "test"},
        )
        for s in subjects
    ]
    return Step(tool_calls=tuple(calls[:20]))


def team(option: str = "offer_10") -> ScriptedLLM:
    """A supervisor that delegates retention and operations, and workers that do the work."""

    def script(system: str, transcript: Sequence[NativeMessage], tools: Sequence[ToolSpec]) -> Step:
        names = {t.name for t in tools}
        results = last_tool_results(transcript)
        if "delegate" in names:
            if results:
                return Step(text="Delegated both tasks.")
            return Step(
                tool_calls=tuple(
                    ("delegate", {"workflow": w, "goal": f"work on {w}", "max_actions": 4})
                    for w in ("retention", "operations")
                )
            )
        workflow = "retention" if "retention" in system else "operations"
        if not results:
            return Step(tool_calls=(("list_subjects", {"workflow": workflow, "limit": 20}),))
        if isinstance(results[-1]["content"], list):
            return _choose_all(workflow, results, option if workflow == "retention" else "notify")
        return Step(text="Done.")

    return ScriptedLLM(script)


def test_supervisor_delegates_within_worker_budgets(schemas: SchemaFactory) -> None:
    business = fresh_business(schemas, team())
    objective = business.objective("retention", "operations", holdout_rate=0)
    report = business.runner.run(objective, requested_by="test", strategy=Strategy.SUPERVISOR)
    assert report.status is RunStatus.COMPLETED
    events = business.events(report.conversation_id)
    tasks = of_type(events, EventType.TASK_COMPLETED)
    assert [t.payload["workflow"] for t in tasks] == ["retention", "operations"]
    assert all(sum(t.payload["results"].values()) <= 4 for t in tasks)
    assert len(business.messages.sent) == 8
    assert report.usage["actions"] == 8


def test_the_supervisor_has_no_tool_that_acts(schemas: SchemaFactory) -> None:
    llm = team()
    business = fresh_business(schemas, llm)
    objective = business.objective("retention", "operations")
    business.runner.run(objective, requested_by="test", strategy=Strategy.SUPERVISOR)
    assert set(map(tuple, llm.tools_offered)) == {
        ("list_workflows", "delegate"),
        ("list_subjects", "choose_option"),
    }


def test_a_hostile_model_cannot_leave_the_allowed_options(schemas: SchemaFactory) -> None:
    """It invents options, subjects, workflows and tools, and repeats itself."""

    def script(_s: str, transcript: Sequence[NativeMessage], _t: Sequence[ToolSpec]) -> Step:
        results = last_tool_results(transcript)
        if not results:
            return Step(tool_calls=(("list_subjects", {"workflow": "retention"}),))
        if not isinstance(results[-1]["content"], list):
            return Step(text="done")
        subject = results[-1]["content"][0]["subject"]

        def choose(**changes: str) -> tuple[str, dict[str, Any]]:
            args = {"workflow": "retention", "subject": subject, "option": "offer_5"}
            return "choose_option", {**args, "reason": "x", **changes}

        return Step(
            tool_calls=(
                choose(option="offer_100"),
                choose(workflow="profitability"),
                choose(subject="cus_999999:2026-11"),
                ("send_offer", {"customer_id": "cus_000001", "discount_percent": 100}),
                ("issue_refund", {"order_id": "ord_000001", "amount_cents": 1}),
                choose(),
                choose(),
            )
        )

    business = fresh_business(schemas, ScriptedLLM(script))
    objective = business.objective("retention", holdout_rate=0)
    report = business.runner.run(objective, requested_by="test", strategy=Strategy.SINGLE)
    results = of_type(business.events(report.conversation_id), EventType.TOOL_RESULT)
    assert [r.payload["ok"] for r in results] == [True] + [False] * 5 + [True, False]
    assert len(business.messages.sent) == 1


def test_a_model_outage_ends_the_run_and_keeps_its_work(schemas: SchemaFactory) -> None:
    calls = 0

    def script(_s: str, transcript: Sequence[NativeMessage], _t: Sequence[ToolSpec]) -> Step:
        nonlocal calls
        calls += 1
        results = last_tool_results(transcript)
        if calls == 1:
            return Step(tool_calls=(("list_subjects", {"workflow": "retention"}),))
        if calls == 2:
            return _choose_all("retention", results, "reminder")
        raise LLMError("down")

    business = fresh_business(schemas, ScriptedLLM(script))
    objective = business.objective("retention", holdout_rate=0)
    report = business.runner.run(objective, requested_by="test", strategy=Strategy.SINGLE)
    assert report.status is RunStatus.FAILED
    assert report.results["executed"] == len(business.messages.sent) > 0


# ------------------------------------------------------------------ units


def test_child_budgets_count_against_the_parent(business: Business) -> None:
    parent = Meter(RunBudget(max_actions=3), business.clock)
    child = parent.child(max_actions=10)
    assert child.budget.max_actions == 3
    child.charge(actions=2)
    parent.charge(actions=1)
    with pytest.raises(BudgetExceededError):
        child.charge(actions=1)
    assert (parent.usage.actions, child.usage.actions) == (3, 2)
    business.clock.advance(timedelta(minutes=30))
    with pytest.raises(BudgetExceededError, match="time"):
        parent.charge()


def test_everything_a_run_did_is_marked_autonomous(business: Business) -> None:
    report = business.runner.run(business.objective("operations"), requested_by="test")
    with business.sessions() as db:
        conversation = db.get_one(ConversationRow, report.conversation_id)
        principals = Counter(db.scalars(select(IdempotencyKeyRow.principal)))
        run = db.get_one(RunRow, report.run_id)
    assert conversation.principal == AUTONOMOUS
    assert principals.keys() == {AUTONOMOUS}
    assert run.usage["actions"] == report.usage["actions"]


def test_withdrawn_consent_takes_effect_before_the_next_action(business: Business) -> None:
    with business.sessions.begin() as db:
        db.execute(update(ConsentRow).values(granted=False))
    report = business.runner.run(business.objective("retention"), requested_by="test")
    assert (report.considered, business.messages.sent) == (0, {})
