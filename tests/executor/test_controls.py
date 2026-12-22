"""Kill switches, shadow mode and spending limits hold whatever the policy says."""

from __future__ import annotations

import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy.orm import Session, sessionmaker

from psa.domain import EventType
from psa.executor import ApprovalBusyError, ExecutionStatus
from psa.executor.service import Submission
from psa.policy import AUTONOMOUS
from psa.runtime.ports import ApprovalResolution
from psa.scheduler.worker import Worker
from psa.store import tenant_sessions
from psa.store.models import ConversationRow
from psa.store.platform import Autonomy, SpendingLimitRow, TenantRow, TenantStatus
from psa.tools import Workspace
from tests.agent.conftest import Shop, item, of_type
from tests.executor.test_safe_execution import OK, Bench, ask_refund, guarded, make_intent
from tests.policy.helpers import NOW

pytestmark = pytest.mark.db


@pytest.fixture
def own(sessions: sessionmaker[Session]) -> Shop:
    """A shop in a tenant of its own, so switches don't affect other tests."""
    tenant_id = f"t_{secrets.token_hex(4)}"
    with sessions.begin() as db:
        db.add(
            TenantRow(
                tenant_id=tenant_id,
                name="Test",
                status=TenantStatus.ACTIVE,
                autonomy=Autonomy.OFF,
                policies={},
                settings={},
                created_at=NOW,
            )
        )
    return Shop(tenant_sessions(sessions, tenant_id))


def configure(shop: Shop, **values: Any) -> None:
    with shop.sessions.begin() as db:
        row = db.query(TenantRow).one()
        for name, value in values.items():
            setattr(row, name, value)


def limit(shop: Shop, **values: Any) -> None:
    with shop.sessions.begin() as db:
        db.add(SpendingLimitRow(limit_id=f"lim_{secrets.token_hex(4)}", window_hours=24, **values))


def refund(bench: Bench, ws: Workspace, cents: int = 1000) -> Submission:
    order = bench.shop.order(items=(item(price=30000),))
    return bench.service.submit(ws, make_intent(bench.shop, ws.conversation_id, order, cents))


def autonomous(bench: Bench) -> Workspace:
    ws = bench.workspace()
    with bench.shop.sessions.begin() as db:
        row = db.get(ConversationRow, ws.conversation_id)
        assert row is not None
        row.principal = AUTONOMOUS
    return ws


def test_autonomy_switch(own: Shop) -> None:
    bench = Bench(own)
    ws = autonomous(bench)
    stopped = refund(bench, ws).execution
    assert stopped is not None
    assert stopped.error_code == "autonomy_off"
    configure(own, autonomy=Autonomy.SHADOW)
    shadow = refund(bench, ws)
    assert (shadow.shadowed, shadow.execution) == (True, None)
    assert len(of_type(own.events(ws.conversation_id), EventType.ACTION_SHADOWED)) == 1
    assert bench.payments.calls == 0
    configure(own, autonomy=Autonomy.LIVE)
    live = refund(bench, ws).execution
    assert live is not None
    assert live.status is ExecutionStatus.EXECUTED


def test_customers_are_served_while_autonomy_is_off(own: Shop) -> None:
    bench = Bench(own)
    done = refund(bench, bench.workspace()).execution
    assert done is not None
    assert done.status is ExecutionStatus.EXECUTED


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"status": TenantStatus.SUSPENDED}, "tenant_suspended"),
        ({"settings": {"paused_actions": ["issue_refund"]}}, "action_paused"),
    ],
)
def test_emergency_stops(own: Shop, change: dict[str, Any], code: str) -> None:
    bench = Bench(own)
    ws = bench.workspace()
    configure(own, **change)
    stopped = refund(bench, ws).execution
    assert stopped is not None
    assert stopped.error_code == code
    assert bench.payments.calls == 0


def test_an_approval_waits_while_the_action_is_paused(own: Shop) -> None:
    order = own.order(items=(item(price=60000),))
    h = guarded(own, [ask_refund(order, 25000), OK])
    approval = h.runtime.handle_user_message(h.conversation_id, "refund").pending_approval_id
    assert approval
    configure(own, settings={"paused_actions": ["issue_refund"]})
    with pytest.raises(ApprovalBusyError):
        h.runtime.resolve_approval(approval, ApprovalResolution.APPROVED, reviewer="lead")
    configure(own, settings={})
    h.runtime.resolve_approval(approval, ApprovalResolution.APPROVED, reviewer="lead")
    assert own.refunded_cents(order) == 25000


@pytest.mark.parametrize(
    ("scope", "cap", "allowed"),
    [
        ({"action": "issue_refund"}, {"max_cents": 2000}, 2),
        ({"action": "issue_refund"}, {"max_cents": 1999}, 1),
        ({"action": "*"}, {"max_count": 3}, 3),
        ({"action": "cancel_order"}, {"max_count": 0}, 4),
    ],
)
def test_limits(own: Shop, scope: dict[str, str], cap: dict[str, int], allowed: int) -> None:
    limit(own, **scope, **cap)
    bench = Bench(own)
    results = [refund(bench, bench.workspace()).execution for _ in range(4)]
    codes = [None if r and r.status is ExecutionStatus.EXECUTED else "limit" for r in results]
    assert codes == [None] * allowed + ["limit"] * (4 - allowed)
    bench.clock.advance(timedelta(hours=24))
    again = refund(bench, bench.workspace()).execution
    assert again is not None
    assert again.status is ExecutionStatus.EXECUTED


def test_concurrent_actions_share_one_limit(own: Shop) -> None:
    limit(own, action="issue_refund", max_cents=3000)
    bench = Bench(own)
    spaces = [bench.workspace() for _ in range(8)]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda ws: refund(bench, ws), spaces))
    assert bench.payments.calls == 3


def test_the_worker_serves_every_active_tenant(sessions: sessionmaker[Session], own: Shop) -> None:
    from psa.integrations.external import External
    from psa.runtime.factory import default_registry
    from psa.tools import SimulatedStripe
    from tests.executor.test_safe_execution import Crash, CrashingGateway

    bench = Bench(own, CrashingGateway(after=True))
    with pytest.raises(Crash):
        refund(bench, bench.workspace())
    bench.clock.advance(timedelta(hours=1))
    worker = Worker(sessions, bench.clock, default_registry(), External(bench.payments))
    lines = [line for line in worker.run_once() if "reconciled" in line]
    assert any("executed" in line for line in lines)
    assert isinstance(bench.payments, SimulatedStripe)
    assert len(bench.payments.receipts) == 1
