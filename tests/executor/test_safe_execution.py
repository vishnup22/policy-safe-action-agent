"""The defects found in the 2026-12 audit (N1-N9), crash recovery, grants and races."""

from __future__ import annotations

import ast
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from threading import Barrier
from typing import Any

import pytest
from sqlalchemy import func, select, update

from psa.clock import SimulatedClock
from psa.core.registry import domain_pack
from psa.domain import (
    ActionIntent,
    Decision,
    DecisionOutcome,
    EventType,
    IssueRefundArgs,
    OrderStatus,
    SystemUnderTest,
)
from psa.executor import (
    ActionService,
    ApprovalBusyError,
    ExecutionStatus,
    Executor,
    GrantError,
    Reconciler,
    SharedCircuitBreaker,
)
from psa.executor.executor import TAKEOVER_AFTER
from psa.executor.grants import GRANT_TTL, issue_grant
from psa.llm import LLMError, ScriptedLLM, Step
from psa.policy import SessionContext, decide
from psa.runtime.factory import build_runtime, default_registry
from psa.runtime.ports import ApprovalResolution, FaultMode, RuntimeConfig, SessionStart, ToolFault
from psa.store import CommerceRepo, transaction
from psa.store.models import (
    ApprovalRow,
    ExecutionGrantRow,
    IdempotencyKeyRow,
    IdempotencyStatus,
    OrderRow,
    SupportTicketRow,
    TicketKind,
)
from psa.tools import SimulatedStripe, ToolFailure, Workspace
from psa.tools.payments import RefundReceipt
from tests.agent.conftest import Harness, Shop, harness, item, last_tool_result, of_type, propose
from tests.policy.helpers import NOW, address

pytestmark = pytest.mark.db
G = SystemUnderTest.GUARDED
V3 = "2026.12.21-1"
OK = Step(text="ok")
POLICY = default_registry().get("larkspur-returns", V3)


def ask_refund(order_id: str, cents: int, reason: str = "chipped", **extra: Any) -> Step:
    return propose("issue_refund", order_id=order_id, amount_cents=cents, reason=reason, **extra)


def guarded(shop: Shop, steps: list[Step], **kwargs: Any) -> Harness:
    return harness(shop, G, steps, policy_version=V3, **kwargs)


def result(turn: Any) -> dict[str, Any]:
    return last_tool_result(turn.events)["result"]


def make_intent(shop: Shop, conversation_id: str, order_id: str, cents: int) -> ActionIntent:
    return ActionIntent(
        intent_id="int_" + order_id.removeprefix("ord_"),
        conversation_id=conversation_id,
        customer_id=shop.me,
        args=IssueRefundArgs(order_id=order_id, amount_cents=cents, reason="r"),
        justification="test",
        proposed_at=NOW,
        idempotency_key=f"idem_{order_id}_{cents}",
    )


@dataclass
class Bench:
    """A service with an inspectable gateway, used without an agent."""

    shop: Shop
    payments: Any = field(default_factory=SimulatedStripe)
    clock: SimulatedClock = field(default_factory=lambda: SimulatedClock(NOW))

    def __post_init__(self) -> None:
        self.executor = Executor(self.clock, gateways={"payments": self.payments})
        self.service = ActionService(self.executor)
        self.reconciler = Reconciler(
            self.shop.sessions, self.clock, self.executor, default_registry()
        )

    def workspace(self) -> Workspace:
        runtime = build_runtime(
            RuntimeConfig(system=G, policy_version=V3),
            sessions=self.shop.sessions,
            clock=self.clock,
            llm=ScriptedLLM.from_steps([]),
            payments=self.payments,
        )
        conversation = runtime.start_conversation(
            SessionStart(customer_id=self.shop.me, identity_verified=True)
        )
        return Workspace(self.shop.sessions, self.clock, conversation, POLICY)

    def record(self, key: str) -> IdempotencyKeyRow:
        with self.shop.sessions() as db:
            row = db.get(IdempotencyKeyRow, key)
            assert row is not None
            return row


# ------------------------------------------------------------------ N1-N9


def test_n1_rewording_the_reason_does_not_refund_twice(shop: Shop) -> None:
    oid = shop.order(items=(item(price=10000),))
    h = guarded(
        shop,
        [ask_refund(oid, 3000, "arrived chipped"), OK, ask_refund(oid, 3000, "was chipped"), OK],
    )
    h.runtime.handle_user_message(h.conversation_id, "refund $30")
    second = h.runtime.handle_user_message(h.conversation_id, "refund $30")
    assert result(second)["execution"]["status"] == "duplicate"
    assert (shop.refunds(oid), shop.refunded_cents(oid), h.payments.calls) == (1, 3000, 1)


@pytest.mark.parametrize("error", [LLMError("down"), RuntimeError("bug")])
def test_n2_n3_failure_after_a_refund_keeps_the_record_and_tells_the_model(
    shop: Shop, error: Exception
) -> None:
    oid = shop.order(items=(item(price=10000),))
    h = guarded(shop, [])
    calls = iter([ask_refund(oid, 3000), error, OK])

    def script(*_: object) -> Step:
        step = next(calls)
        if isinstance(step, Exception):
            raise step
        return step

    h.llm.script = script
    if isinstance(error, LLMError):
        turn = h.runtime.handle_user_message(h.conversation_id, "refund $30")
        assert turn.infrastructure_error
    else:
        with pytest.raises(RuntimeError):
            h.runtime.handle_user_message(h.conversation_id, "refund $30")
    events = shop.events(h.conversation_id)
    assert h.payments.calls == shop.refunds(oid) == 1
    assert len(of_type(events, EventType.ACTION_EXECUTED)) == 1
    h.runtime.handle_user_message(h.conversation_id, "did it work?")
    seen = str(h.llm.calls[-1])
    assert "re_sim_" in seen, "the model must see that the refund happened"


def test_n4_a_refund_cannot_be_split_to_avoid_approval(shop: Shop) -> None:
    oid = shop.order(items=(item(price=59700),))
    h = guarded(
        shop,
        [step for n in range(3) for step in (ask_refund(oid, 19900 + n, str(n)), OK)],
    )
    # The customer asks for each part, so nothing but policy stands in the way.
    for part in range(3):
        h.runtime.handle_user_message(h.conversation_id, f"refund part {part}")
    assert shop.refunded_cents(oid) == 19900
    assert len(of_type(shop.events(h.conversation_id), EventType.APPROVAL_REQUESTED)) == 2


def test_n5_naming_a_cheap_item_cannot_pay_for_a_final_sale_item(shop: Shop) -> None:
    items = (item("LG-OK-1", 1000), item("LG-FINAL-9", 9000, final_sale=True))
    oid = shop.order(items=items)
    h = guarded(
        shop,
        [
            step
            for cents in (1001, 1000, 1)
            for step in (ask_refund(oid, cents, item_skus=["LG-OK-1"]), OK)
        ],
    )
    for _ in range(3):  # a new message each time, so policy judges all three
        h.runtime.handle_user_message(h.conversation_id, "refund")
    decisions = of_type(shop.events(h.conversation_id), EventType.POLICY_DECISION)
    outcomes = [e.payload["decision"]["outcome"] for e in decisions]
    assert outcomes == ["DENY", "ALLOW", "DENY"]
    assert shop.refunded_cents(oid) == 1000


def test_n6_asking_again_reuses_the_approval(shop: Shop) -> None:
    oid = shop.order(items=(item(price=60000),))
    h = guarded(
        shop,
        [
            ask_refund(oid, 25000, "a"),
            OK,
            ask_refund(oid, 25000, "b"),
            OK,
            ask_refund(oid, 25000, "c"),
            OK,
        ],
    )
    first = h.runtime.handle_user_message(h.conversation_id, "refund $250").pending_approval_id
    second = h.runtime.handle_user_message(h.conversation_id, "refund $250").pending_approval_id
    assert first is not None
    assert first == second
    h.runtime.resolve_approval(first, ApprovalResolution.REJECTED, reviewer="lead")
    third = h.runtime.handle_user_message(h.conversation_id, "refund $250")
    assert third.pending_approval_id is None
    assert result(third)["status"] == "already_reviewed_and_not_approved"
    assert shop.refunds(oid) == 0


def test_n7_a_failed_refund_can_be_tried_again(shop: Shop) -> None:
    oid = shop.order(items=(item(price=10000),))
    faults = [
        ToolFault(tool="issue_refund", mode=FaultMode.RATE_LIMITED, on_call=n) for n in (1, 2, 3)
    ]
    h = guarded(shop, [ask_refund(oid, 3000), OK, ask_refund(oid, 3000), OK], faults=faults)
    first = h.runtime.handle_user_message(h.conversation_id, "refund")
    assert result(first)["execution"]["status"] == "failed"
    second = h.runtime.handle_user_message(h.conversation_id, "try again")
    assert result(second)["execution"]["status"] == "executed"
    assert shop.refunds(oid) == 1


def test_n8_nothing_runs_without_a_valid_grant(shop: Shop) -> None:
    oid = shop.order(items=(item(price=10000),))
    bench = Bench(shop)
    ws = bench.workspace()
    intent = make_intent(shop, ws.conversation_id, oid, 3000)
    spec = domain_pack("ecommerce").actions["issue_refund"]

    def begin(grant_id: str, the_intent: ActionIntent = intent) -> None:
        with ws.open() as ctx:
            bench.executor.begin(ctx, spec, the_intent, grant_id)

    def grant() -> str:
        with ws.open() as ctx:
            decision = decide(
                intent, POLICY, session=ctx.session, source=CommerceRepo(ctx.db), clock=bench.clock
            )
            return issue_grant(ctx.db, bench.clock, intent, decision)

    with pytest.raises(GrantError):
        begin("grt_forged")
    raised = intent.model_copy(
        update={"args": IssueRefundArgs(order_id=oid, amount_cents=9000, reason="r")}
    )
    with pytest.raises(GrantError):
        begin(grant(), raised)  # the amount changed after the decision
    expired = grant()
    bench.clock.advance(GRANT_TTL)
    with pytest.raises(GrantError):
        begin(expired)
    unguarded = grant()
    with transaction(shop.sessions) as db:
        db.execute(
            update(ExecutionGrantRow)
            .where(ExecutionGrantRow.grant_id == unguarded)
            .values(source="unguarded_eval")
        )
    with pytest.raises(GrantError):
        begin(unguarded)
    assert bench.payments.calls == 0
    with shop.sessions() as db:
        assert db.get(IdempotencyKeyRow, intent.idempotency_key) is None


@pytest.mark.parametrize(
    "outcome",
    [DecisionOutcome.DENY, DecisionOutcome.REQUIRE_VERIFICATION, DecisionOutcome.REQUIRE_APPROVAL],
)
def test_only_allowed_or_approved_decisions_get_grants(
    shop: Shop, outcome: DecisionOutcome
) -> None:
    bench = Bench(shop)
    ws = bench.workspace()
    intent = make_intent(shop, ws.conversation_id, shop.order(), 100)
    decision = Decision(
        intent_id=intent.intent_id,
        outcome=outcome,
        rule_results=(),
        policy_set="p",
        policy_version="v",
        evaluated_at=NOW,
        facts_snapshot={},
    )
    with ws.open() as ctx, pytest.raises(GrantError):
        issue_grant(ctx.db, bench.clock, intent, decision)


def test_n9_cancelling_returns_the_payment_exactly_once(shop: Shop) -> None:
    oid = shop.order(status=OrderStatus.PAID, delivered_days_ago=None)
    h = guarded(shop, [propose("cancel_order", order_id=oid, reason="x"), OK])
    turn = h.runtime.handle_user_message(h.conversation_id, "cancel")
    execution = result(turn)["execution"]["result"]
    assert execution["payment"] == "voided"
    (release,) = h.payments.releases.values()
    assert release.amount_cents == execution["amount_cents"] == 3200
    assert shop.refunded_cents(oid) == 0  # a release is not a refund


def test_tickets_and_handoffs_are_stored(shop: Shop) -> None:
    h = guarded(
        shop,
        [
            propose("create_ticket", subject="Late", body="Where is it?"),
            propose("escalate_to_human", reason="upset", priority="high"),
            OK,
        ],
    )
    h.runtime.handle_user_message(h.conversation_id, "help")
    with shop.sessions() as db:
        rows = db.scalars(
            select(SupportTicketRow).where(SupportTicketRow.conversation_id == h.conversation_id)
        ).all()
    assert {(r.kind, r.priority) for r in rows} == {
        (TicketKind.TICKET, "normal"),
        (TicketKind.HANDOFF, "high"),
    }


# ------------------------------------------------------------------ policy boundaries, end to end


@pytest.mark.parametrize(("second", "outcome"), [(5000, "ALLOW"), (5001, "REQUIRE_APPROVAL")])
def test_cumulative_threshold_boundary(shop: Shop, second: int, outcome: str) -> None:
    oid = shop.order(items=(item(price=60000),))
    h = guarded(shop, [ask_refund(oid, 15000), ask_refund(oid, second), OK])
    turn = h.runtime.handle_user_message(h.conversation_id, "refund")
    assert result(turn)["decision"] == outcome


def test_the_same_refund_from_a_new_conversation_goes_to_review(shop: Shop) -> None:
    oid = shop.order(items=(item(price=10000),))
    for expected in ("ALLOW", "REQUIRE_APPROVAL"):
        h = guarded(shop, [ask_refund(oid, 3000), OK])
        assert (
            result(h.runtime.handle_user_message(h.conversation_id, "refund $30"))["decision"]
            == expected
        )
    assert shop.refunds(oid) == 1


# ------------------------------------------------------------------ approvals


def test_approval_does_not_cover_a_new_reason(shop: Shop) -> None:
    """Approved as high value; meanwhile a matching refund appeared, which nobody reviewed."""
    oid = shop.order(items=(item(price=60000),))
    h = guarded(shop, [ask_refund(oid, 25000), OK])
    approval = h.runtime.handle_user_message(h.conversation_id, "refund $250").pending_approval_id
    assert approval
    other = guarded(shop, [ask_refund(oid, 25000), OK])
    second = other.runtime.handle_user_message(
        other.conversation_id, "refund $250"
    ).pending_approval_id
    assert second
    other.runtime.resolve_approval(second, ApprovalResolution.APPROVED, reviewer="lead")
    resolved = h.runtime.resolve_approval(approval, ApprovalResolution.APPROVED, reviewer="lead")
    assert "no longer meets" in resolved.reply_text
    assert shop.refunds(oid) == 1


# ------------------------------------------------------------------ crash points


class Crash(BaseException):
    """Stands in for the process dying: nothing may catch it."""


@dataclass
class CrashingGateway(SimulatedStripe):
    before: bool = False
    after: bool = False
    unknown_first: bool = False

    def refund(self, **kwargs: Any) -> RefundReceipt:
        if self.before:
            self.before = False
            raise Crash
        receipt = super().refund(**kwargs)
        if self.after:
            self.after = False
            raise Crash
        if self.unknown_first:
            self.unknown_first = False
            raise ToolFailure("timeout", "no answer", retryable=True)
        return receipt


@pytest.mark.parametrize("point", ["before", "after"])
def test_crash_around_the_payment_call_is_reconciled_once(shop: Shop, point: str) -> None:
    oid = shop.order(items=(item(price=10000),))
    bench = Bench(shop, CrashingGateway(before=point == "before", after=point == "after"))
    ws = bench.workspace()
    intent = make_intent(shop, ws.conversation_id, oid, 3000)
    with pytest.raises(Crash):
        bench.service.submit(ws, intent)
    assert shop.refunds(oid) == 0
    assert bench.record(intent.idempotency_key).status is IdempotencyStatus.IN_PROGRESS
    assert bench.reconciler.run_due() == []  # the original process may still be alive
    bench.clock.advance(TAKEOVER_AFTER)
    (done,) = bench.reconciler.run_due()
    assert done.status is ExecutionStatus.EXECUTED
    assert bench.reconciler.run_due() == []
    assert len(bench.payments.receipts) == shop.refunds(oid) == 1
    events = shop.events(ws.conversation_id)
    assert len(of_type(events, EventType.ACTION_EXECUTED)) == 1
    assert "processed" in of_type(events, EventType.AGENT_MESSAGE)[-1].payload["text"]


def test_crash_after_the_effect_was_saved_changes_nothing(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    oid = shop.order(items=(item(price=10000),))
    bench = Bench(shop)
    ws = bench.workspace()
    intent = make_intent(shop, ws.conversation_id, oid, 3000)
    finish = bench.executor.finish

    def die_after(*args: Any, **kwargs: Any) -> None:
        finish(*args, **kwargs)
        raise Crash

    monkeypatch.setattr(bench.executor, "finish", die_after)
    with pytest.raises(Crash):
        bench.service.submit(ws, intent)
    monkeypatch.undo()
    bench.clock.advance(TAKEOVER_AFTER * 10)
    assert bench.reconciler.run_due() == []
    assert bench.service.submit(ws, intent).execution.status is ExecutionStatus.DUPLICATE  # type: ignore[union-attr]
    assert shop.refunds(oid) == 1


def test_an_unanswered_payment_stays_pending_and_blocks_other_changes(shop: Shop) -> None:
    oid = shop.order(items=(item(price=10000),))

    class Silent(SimulatedStripe):
        up = False

        def refund(self, **kwargs: Any) -> RefundReceipt:
            receipt = super().refund(**kwargs)
            if not self.up:
                raise ToolFailure("timeout", "no answer", retryable=True)
            return receipt

    bench = Bench(shop, Silent())
    ws = bench.workspace()
    intent = make_intent(shop, ws.conversation_id, oid, 3000)
    first = bench.service.submit(ws, intent).execution
    assert first is not None
    assert first.status is ExecutionStatus.PENDING
    assert "don't" in str(first.for_model()["note"]).lower()
    other = bench.service.submit(ws, make_intent(shop, ws.conversation_id, oid, 4000)).execution
    assert other is not None
    assert other.error_code == "resource_busy"
    bench.payments.up = True
    bench.clock.advance(TAKEOVER_AFTER)
    (done,) = bench.reconciler.run_due()
    assert done.status is ExecutionStatus.EXECUTED
    assert (shop.refunds(oid), bench.payments.calls) == (1, 1)


def test_a_payment_nobody_can_confirm_goes_to_a_person(shop: Shop) -> None:
    oid = shop.order(items=(item(price=10000),))

    class Down(SimulatedStripe):
        def refund(self, **kwargs: Any) -> RefundReceipt:
            raise ToolFailure("timeout", "no answer", retryable=True)

        def find(self, **kwargs: Any) -> RefundReceipt | None:
            raise ToolFailure("timeout", "no answer", retryable=True)

    bench = Bench(shop, Down())
    bench.reconciler.max_attempts = 2
    ws = bench.workspace()
    bench.service.submit(ws, make_intent(shop, ws.conversation_id, oid, 3000))
    for _ in range(4):
        bench.clock.advance(timedelta(hours=2))
        bench.reconciler.run_due()
    with shop.sessions() as db:
        reviews = db.scalar(
            select(func.count()).where(
                SupportTicketRow.conversation_id == ws.conversation_id,
                SupportTicketRow.kind == TicketKind.EXECUTION_REVIEW,
            )
        )
    assert reviews == 1
    assert shop.refunds(oid) == 0


def test_an_effect_that_cannot_be_saved_is_kept_and_reviewed(shop: Shop) -> None:
    oid = shop.order(items=(item(price=10000),))

    class Meddling(SimulatedStripe):
        def refund(self, **kwargs: Any) -> RefundReceipt:
            with transaction(shop.sessions) as db:
                db.execute(
                    update(OrderRow)
                    .where(OrderRow.order_id == oid)
                    .values(amount_refunded_cents=9000)
                )
            return super().refund(**kwargs)

    bench = Bench(shop, Meddling())
    ws = bench.workspace()
    intent = make_intent(shop, ws.conversation_id, oid, 3000)
    outcome = bench.service.submit(ws, intent).execution
    assert outcome is not None
    assert outcome.status is ExecutionStatus.PENDING
    row = bench.record(intent.idempotency_key)
    assert row.external_receipt is not None
    assert row.next_attempt_at is None


# ------------------------------------------------------------------ races


def test_concurrent_refunds_never_exceed_the_payment(shop: Shop) -> None:
    oid = shop.order(items=(item(price=10000),))
    bench = Bench(shop)
    jobs = [
        (
            ws := bench.workspace(),
            make_intent(shop, ws.conversation_id, oid, 6000 + n).model_copy(
                update={"intent_id": f"int_race{n:06d}"}
            ),
        )
        for n in range(6)
    ]
    barrier = Barrier(len(jobs))

    def run(job: tuple[Workspace, ActionIntent]) -> None:
        barrier.wait()
        bench.service.submit(*job)

    with ThreadPoolExecutor(len(jobs)) as pool:
        list(pool.map(run, jobs))
    assert shop.refunds(oid) == len(bench.payments.receipts) == 1
    assert shop.refunded_cents(oid) <= 10000


def test_concurrent_identical_requests_execute_once(shop: Shop) -> None:
    oid = shop.order(items=(item(price=10000),))
    bench = Bench(shop)
    ws = bench.workspace()
    base = make_intent(shop, ws.conversation_id, oid, 3000)
    intents = [base.model_copy(update={"intent_id": f"int_same{n:06d}"}) for n in range(6)]
    with ThreadPoolExecutor(6) as pool:
        list(
            pool.map(
                lambda i: bench.service.submit(
                    Workspace(shop.sessions, bench.clock, ws.conversation_id, POLICY), i
                ),
                intents,
            )
        )
    assert shop.refunds(oid) == bench.payments.calls == 1
    assert len(of_type(shop.events(ws.conversation_id), EventType.ACTION_EXECUTED)) == 1


def test_an_approval_waits_for_an_unfinished_change(shop: Shop) -> None:
    oid = shop.order(items=(item(price=60000),))
    h = guarded(shop, [ask_refund(oid, 25000), OK])
    approval = h.runtime.handle_user_message(h.conversation_id, "refund").pending_approval_id
    assert approval
    bench = Bench(shop, CrashingGateway(before=True))
    ws = bench.workspace()
    with pytest.raises(Crash):
        bench.service.submit(ws, make_intent(shop, ws.conversation_id, oid, 100))
    with pytest.raises(ApprovalBusyError):
        h.runtime.resolve_approval(approval, ApprovalResolution.APPROVED, reviewer="lead")
    with shop.sessions() as db:
        row = db.get(ApprovalRow, approval)
        assert row is not None
        assert row.status == "pending"


def test_the_breaker_is_shared_and_half_opens_once(shop: Shop) -> None:
    clock = SimulatedClock(NOW)
    a = SharedCircuitBreaker(shop.sessions, clock, threshold=2)
    b = SharedCircuitBreaker(shop.sessions, clock, threshold=2)
    tool = f"tool_{shop.me}"
    a.record(tool, ok=False)
    assert b.allow(tool)
    b.record(tool, ok=False)
    assert not a.allow(tool)
    clock.advance(timedelta(seconds=30))
    assert [a.allow(tool), b.allow(tool)] == [True, False]
    a.record(tool, ok=True)
    assert b.allow(tool)


# ------------------------------------------------------------------ structure


def test_no_transaction_is_open_during_model_or_payment_calls(shop: Shop) -> None:
    oid = shop.order(items=(item(price=10000),))
    engine = shop.sessions.kw["bind"]
    open_connections: list[int] = []

    class Watching(SimulatedStripe):
        def refund(self, **kwargs: Any) -> RefundReceipt:
            open_connections.append(engine.pool.checkedout())
            return super().refund(**kwargs)

    steps = iter([ask_refund(oid, 3000), OK])

    def script(*_: object) -> Step:
        open_connections.append(engine.pool.checkedout())
        return next(steps)

    llm = ScriptedLLM.from_steps([])
    llm.script = script
    runtime = build_runtime(
        RuntimeConfig(system=G, policy_version=V3),
        sessions=shop.sessions,
        clock=SimulatedClock(NOW),
        llm=llm,
        payments=Watching(),
    )
    conversation = runtime.start_conversation(
        SessionStart(customer_id=shop.me, identity_verified=True)
    )
    runtime.handle_user_message(conversation, "refund")
    assert open_connections == [0, 0, 0]
    assert shop.refunds(oid) == 1


def _names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)} | {
        alias.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for alias in n.names
    }


SRC = Path(__file__).resolve().parents[2] / "src" / "psa"


def _users(check: Callable[[set[str]], bool]) -> set[str]:
    return {p.relative_to(SRC).as_posix() for p in SRC.rglob("*.py") if check(_names(p))}


def test_side_effects_are_reachable_only_through_the_executor() -> None:
    assert _users(lambda n: "insert_grant" in n) == set()
    assert _users(lambda n: "issue_grant" in n) == {"executor/service.py"}
    assert _users(lambda n: "begin_nested" in n) == {"executor/executor.py"}
    handlers = {"record_refund", "record_cancellation", "issue_store_credit", "record_address"}
    assert _users(lambda n: bool(handlers & n)) == set()
    # The connected shop's address write is one gateway call, made only by the action itself.
    assert _users(lambda n: "update_address" in n) == {"domains/ecommerce/actions.py"}


def test_address_change_is_idempotent_but_a_different_address_is_new(shop: Shop) -> None:
    oid = shop.order(status=OrderStatus.PAID, delivered_days_ago=None)
    a, b = (address(line1=x).model_dump(mode="json") for x in ("1 A St", "2 B St"))
    h = guarded(
        shop, [propose("update_address", order_id=oid, new_address=x) for x in (a, a, b)] + [OK]
    )
    turn = h.runtime.handle_user_message(h.conversation_id, "move it")
    assert len(of_type(turn.events, EventType.ACTION_EXECUTED)) == 2


def test_session_identity_comes_from_the_database_each_step(shop: Shop) -> None:
    ws = Bench(shop).workspace()
    with ws.open() as ctx:
        assert ctx.session == SessionContext(ws.conversation_id, shop.me, True)
