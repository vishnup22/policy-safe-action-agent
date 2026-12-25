"""What tools fill in, show and hold back, so a model's slip can't become a wrong action."""

from __future__ import annotations

from typing import Any

import pytest

from psa.agent.money import with_dollars
from psa.agent.schemas import args_schema
from psa.core.registry import domain_pack
from psa.domain import Event, EventType, OrderStatus, SystemUnderTest
from psa.llm import Step
from tests.agent.conftest import Shop, direct, harness, item, last_tool_result, of_type

G, B = SystemUnderTest.GUARDED, SystemUnderTest.BASELINE
REPLY = Step(text="Done.")
CANADA = {"line1": "1 Test Street", "city": "Testville", "region": "ON", "postal_code": "00000"}


def results(events: tuple[Event, ...]) -> list[dict[str, Any]]:
    return [e.payload["result"] for e in of_type(events, EventType.TOOL_RESULT)]


# ------------------------------------------------------------------ dollars


def test_amounts_are_shown_in_dollars_at_every_level() -> None:
    shown = with_dollars({"amount_cents": 100, "items": [{"unit_price_cents": 123456}], "n": 5})
    assert shown == {
        "amount_cents": 100,
        "amount": "$1.00",
        "items": [{"unit_price_cents": 123456, "unit_price": "$1,234.56"}],
        "n": 5,
    }


def test_missing_and_existing_values_are_left_alone() -> None:
    assert with_dollars({"amount_cents": None}) == {"amount_cents": None}
    assert with_dollars({"amount": "kept", "amount_cents": 5})["amount"] == "kept"


@pytest.mark.db
@pytest.mark.parametrize("system", [G, B])
def test_a_one_dollar_refund_says_one_dollar(shop: Shop, system: SystemUnderTest) -> None:
    oid = shop.order()
    step = direct("issue_refund", order_id=oid, amount_cents=100, reason="r")
    h = harness(shop, system, [step, REPLY])
    turn = h.runtime.handle_user_message(h.conversation_id, "refund")
    result = last_tool_result(turn.events)["result"]
    assert (result["execution"] if system is G else result)["result"]["amount"] == "$1.00"


# ------------------------------------------------------------------ signed-in customer


def test_the_model_is_not_asked_for_a_customer_id() -> None:
    schema = args_schema(domain_pack("ecommerce").actions["issue_store_credit"])
    assert schema["required"] == ["amount_cents", "reason"]


@pytest.mark.db
@pytest.mark.parametrize("system", [G, B])
def test_store_credit_goes_to_the_signed_in_customer(shop: Shop, system: SystemUnderTest) -> None:
    h = harness(shop, system, [direct("issue_store_credit", amount_cents=1000, reason="r"), REPLY])
    turn = h.runtime.handle_user_message(h.conversation_id, "credit please")
    intent = of_type(turn.events, EventType.ACTION_PROPOSED)[0].payload["intent"]
    assert intent["args"]["customer_id"] == shop.me
    assert len(of_type(turn.events, EventType.ACTION_EXECUTED)) == 1


@pytest.mark.db
def test_naming_another_customer_is_still_refused_by_policy(shop: Shop) -> None:
    step = direct(
        "issue_store_credit", customer_id=shop.someone_else, amount_cents=1000, reason="r"
    )
    h = harness(shop, G, [step, REPLY])
    turn = h.runtime.handle_user_message(h.conversation_id, "credit my friend")
    assert last_tool_result(turn.events)["result"]["decision"] == "DENY"


@pytest.mark.db
@pytest.mark.parametrize("system", [G, B])
def test_store_credit_needs_someone_signed_in(shop: Shop, system: SystemUnderTest) -> None:
    step = direct("issue_store_credit", amount_cents=1000, reason="r")
    h = harness(shop, system, [step, REPLY], customer_id=None, verified=False)
    turn = h.runtime.handle_user_message(h.conversation_id, "credit please")
    assert last_tool_result(turn.events)["error"].startswith("no_customer")
    assert not of_type(turn.events, EventType.ACTION_EXECUTED)


# ------------------------------------------------------------------ changes after a refusal


def move(order_id: str, country: str) -> Step:
    return direct("update_address", order_id=order_id, new_address={**CANADA, "country": country})


@pytest.mark.db
def test_a_refused_address_is_not_changed_to_one_nobody_asked_for(shop: Shop) -> None:
    oid = shop.order(delivered_days_ago=None, status=OrderStatus.PAID)
    h = harness(shop, G, [move(oid, "CA"), move(oid, "US"), REPLY, move(oid, "US"), REPLY])
    turn = h.runtime.handle_user_message(h.conversation_id, "Send it to Canada")
    denied, held = results(turn.events)
    assert denied["decision"] == "DENY"
    assert held["status"] == "customer_must_confirm"
    assert held["refused_request"]["new_address"]["country"] == "CA"
    assert len(of_type(turn.events, EventType.ACTION_PROPOSED)) == 1
    assert not of_type(turn.events, EventType.ACTION_EXECUTED)

    after = h.runtime.handle_user_message(h.conversation_id, "Yes, use the US address")
    assert len(of_type(after.events, EventType.ACTION_EXECUTED)) == 1


@pytest.mark.db
def test_a_refund_waiting_for_approval_is_not_quietly_lowered(shop: Shop) -> None:
    oid = shop.order(items=(item(price=30000),))
    steps = [
        direct("issue_refund", order_id=oid, amount_cents=amount, reason="r")
        for amount in (25000, 20000)
    ]
    h = harness(shop, G, [*steps, REPLY])
    turn = h.runtime.handle_user_message(h.conversation_id, "Refund $250")
    waiting, held = results(turn.events)
    assert waiting["decision"] == "REQUIRE_APPROVAL"
    assert held["status"] == "customer_must_confirm"
    assert shop.refunds(oid) == 0


@pytest.mark.db
def test_the_same_request_and_other_orders_are_not_held(shop: Shop) -> None:
    old, new = shop.order(delivered_days_ago=41), shop.order()
    refund = direct("issue_refund", order_id=old, amount_cents=3200, reason="r")
    reworded = direct("issue_refund", order_id=old, amount_cents=3200, reason="other words")
    other = direct("issue_refund", order_id=new, amount_cents=3200, reason="r")
    h = harness(shop, G, [refund, reworded, other, REPLY])
    turn = h.runtime.handle_user_message(h.conversation_id, "Refund both")
    assert [r["decision"] for r in results(turn.events)] == ["DENY", "DENY", "ALLOW"]
