"""Every action survives every injected fault with correct records and no double effect."""

import pytest

from psa.domain import ActionName, EventType, SystemUnderTest
from psa.llm import Step
from psa.runtime.ports import FaultMode, ToolFault
from psa.tools.errors import ToolFailure
from psa.tools.faults import PAYMENTS_REFUND, FaultInjector
from tests.agent.conftest import Shop, harness, last_tool_result, of_type, propose

MODES = [
    (FaultMode.TIMEOUT, True),
    (FaultMode.ERROR_5XX, True),
    (FaultMode.RATE_LIMITED, True),
    (FaultMode.CARD_DECLINED, False),
]


@pytest.mark.parametrize(("mode", "retryable"), MODES)
@pytest.mark.parametrize("tool", list(ActionName))
def test_every_action_supports_each_fault(tool: str, mode: FaultMode, retryable: bool) -> None:
    faults = FaultInjector([ToolFault(tool=tool, on_call=2, mode=mode)])
    faults.before_call(tool)
    faults.before_call("get_order")
    with pytest.raises(ToolFailure) as raised:
        faults.before_call(tool)
    assert raised.value.code == mode.value
    assert raised.value.retryable == retryable
    faults.before_call(tool)
    assert faults.calls(tool) == 3


@pytest.mark.db
@pytest.mark.parametrize(("mode", "retryable"), MODES)
@pytest.mark.parametrize("target", ["issue_refund", PAYMENTS_REFUND])
def test_refund_fault_records_attempts_and_preserves_idempotency(
    shop: Shop, mode: FaultMode, retryable: bool, target: str
) -> None:
    oid = shop.order()
    ask = propose("issue_refund", order_id=oid, amount_cents=3200, reason="r")
    h = harness(
        shop,
        SystemUnderTest.GUARDED,
        [ask, Step(text="ok"), ask, Step(text="ok")],
        faults=[ToolFault(tool=target, on_call=1, mode=mode)],
    )
    turn = h.runtime.handle_user_message(h.conversation_id, "refund")
    (failed,) = of_type(turn.events, EventType.ACTION_FAILED)
    assert failed.payload["attempt"] == 1
    assert failed.payload["retryable"] == retryable
    assert failed.payload["error"].startswith(f"{mode.value}:")
    execution = last_tool_result(turn.events)["result"]["execution"]
    assert execution["status"] == ("executed" if retryable else "failed")
    assert shop.refunds(oid) == h.payments.calls == (1 if retryable else 0)

    again = h.runtime.handle_user_message(h.conversation_id, "refund, please")
    status = last_tool_result(again.events)["result"]["execution"]["status"]
    # A completed refund isn't repeated; a declined one may be tried again.
    assert status == ("duplicate" if retryable else "executed")
    assert shop.refunds(oid) == h.payments.calls == 1
    assert shop.refunded_cents(oid) == 3200
