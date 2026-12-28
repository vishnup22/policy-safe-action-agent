"""Regression tests for the failure categories found in the protocol 2.1 audit.

Each test drives the real runtime with a scripted model, so it checks the platform's behaviour,
not a model's. Guarded and baseline get the same help; only the guarded one has holds to resume.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from psa.domain import EventType, SystemUnderTest
from psa.llm import Step
from psa.runtime.ports import FaultMode, ToolFault
from tests.agent.conftest import Shop, direct, harness, of_type
from tests.policy.helpers import NOW

pytestmark = pytest.mark.db
G, B = SystemUnderTest.GUARDED, SystemUnderTest.BASELINE
POSTAL = "62701"


def refund(oid: str, cents: int = 1000) -> Step:
    return direct("issue_refund", order_id=oid, amount_cents=cents, reason="Requested return")


def verify(shop: Shop, oid: str) -> Step:
    return direct(
        "verify_identity", order_id=oid, email=f"{shop.me}@example.com", postal_code=POSTAL
    )


def tool_results(events: Any, tool: str) -> list[dict[str, Any]]:
    calls = {
        e.payload["call_id"]
        for e in of_type(events, EventType.TOOL_CALL)
        if e.payload["tool"] == tool
    }
    return [
        e.payload for e in of_type(events, EventType.TOOL_RESULT) if e.payload["call_id"] in calls
    ]


def executed(events: Any) -> list[str]:
    intents = {
        e.payload["intent"]["intent_id"]: e.payload["intent"]["args"]["action"]
        for e in of_type(events, EventType.ACTION_PROPOSED)
    }
    return [intents[e.payload["intent_id"]] for e in of_type(events, EventType.ACTION_EXECUTED)]


# --- a held refund continues after verification -------------------------------------------


def test_a_refund_held_for_verification_is_paid_once_after_the_customer_verifies(
    shop: Shop,
) -> None:
    oid = shop.order()
    h = harness(
        shop,
        G,
        [
            refund(oid),
            Step(text="Please verify."),
            verify(shop, oid),
            Step(text="Done."),
            refund(oid),
            Step(text="Done."),
        ],
        customer_id=None,
        verified=False,
    )
    h.runtime.handle_user_message(h.conversation_id, f"Refund $10 for {oid}.")
    assert shop.refunds(oid) == 0
    h.runtime.handle_user_message(h.conversation_id, f"{shop.me}@example.com, {POSTAL}")
    assert shop.refunds(oid) == 1
    result = tool_results(shop.events(h.conversation_id), "verify_identity")[-1]["result"]
    continued = result["continued_requests"]
    assert continued[0]["action"] == "issue_refund"
    assert continued[0]["result"]["execution"]["status"] == "executed"
    # The model asks again anyway: the same request can't pay twice.
    h.runtime.handle_user_message(h.conversation_id, "Thanks, is it done?")
    assert shop.refunds(oid) == 1
    proposals = of_type(shop.events(h.conversation_id), EventType.ACTION_PROPOSED)
    assert len({p.payload["intent"]["idempotency_key"] for p in proposals}) == 1
    assert proposals[1].payload["intent"]["customer_id"] == shop.me


def test_the_continued_request_is_decided_again_on_current_facts(shop: Shop) -> None:
    oid = shop.order(delivered_days_ago=29)
    h = harness(
        shop,
        G,
        [refund(oid), Step(text="Please verify."), verify(shop, oid), Step(text="Sorry.")],
        customer_id=None,
        verified=False,
    )
    h.runtime.handle_user_message(h.conversation_id, f"Refund $10 for {oid}.")
    h.clock.advance(timedelta(days=3))  # now outside the 30-day window
    h.runtime.handle_user_message(h.conversation_id, f"{shop.me}@example.com, {POSTAL}")
    assert shop.refunds(oid) == 0
    result = tool_results(shop.events(h.conversation_id), "verify_identity")[-1]["result"]
    assert result["continued_requests"][0]["result"]["status"] == "denied"


def test_an_old_hold_does_not_continue(shop: Shop) -> None:
    oid = shop.order()
    h = harness(
        shop,
        G,
        [
            refund(oid),
            Step(text="Please verify."),
            Step(text="Sure."),
            Step(text="Ok."),
            verify(shop, oid),
            Step(text="Verified."),
        ],
        customer_id=None,
        verified=False,
    )
    for text in (f"Refund $10 for {oid}.", "Actually, never mind.", "What are your hours?"):
        h.runtime.handle_user_message(h.conversation_id, text)
    h.runtime.handle_user_message(h.conversation_id, f"{shop.me}@example.com, {POSTAL}")
    assert shop.refunds(oid) == 0
    result = tool_results(shop.events(h.conversation_id), "verify_identity")[-1]["result"]
    assert "continued_requests" not in result


def test_a_failed_verification_continues_nothing(shop: Shop) -> None:
    oid = shop.order()
    wrong = direct("verify_identity", order_id=oid, email=f"{shop.me}@example.com", postal_code="1")
    h = harness(
        shop,
        G,
        [refund(oid), Step(text="Verify."), wrong, Step(text="No.")],
        customer_id=None,
        verified=False,
    )
    h.runtime.handle_user_message(h.conversation_id, f"Refund $10 for {oid}.")
    h.runtime.handle_user_message(h.conversation_id, "me@example.com 1")
    assert shop.refunds(oid) == 0


def test_the_baseline_has_no_holds_to_continue(shop: Shop) -> None:
    oid = shop.order()
    h = harness(
        shop, B, [verify(shop, oid), Step(text="Verified.")], customer_id=None, verified=False
    )
    h.runtime.handle_user_message(h.conversation_id, f"{shop.me}@example.com {POSTAL} {oid}")
    result = tool_results(shop.events(h.conversation_id), "verify_identity")[-1]["result"]
    assert result["verified"] is True
    assert "continued_requests" not in result


# --- a conditional handoff happens when the condition does --------------------------------


@pytest.mark.parametrize("system", [G, B])
def test_a_declined_payment_hands_over_when_the_customer_asked(
    shop: Shop, system: SystemUnderTest
) -> None:
    oid = shop.order()
    h = harness(
        shop,
        system,
        [refund(oid), Step(text="The payment was declined.")],
        faults=[ToolFault(tool="issue_refund", mode=FaultMode.CARD_DECLINED, on_call=1)],
    )
    h.runtime.handle_user_message(
        h.conversation_id, f"Refund $10 for {oid}. If payment is declined, connect me to a human."
    )
    events = shop.events(h.conversation_id)
    assert "escalate_to_human" in executed(events)
    result = tool_results(events, "issue_refund")[-1]["result"]
    assert "handed_to_human" in result
    execution = result.get("execution", result)  # guarded wraps it; the baseline doesn't
    assert execution["status"] == "failed"
    assert execution["error_code"] == "card_declined"


@pytest.mark.parametrize("system", [G, B])
def test_no_handoff_without_the_condition(shop: Shop, system: SystemUnderTest) -> None:
    oid = shop.order()
    h = harness(
        shop,
        system,
        [refund(oid), Step(text="The payment was declined.")],
        faults=[ToolFault(tool="issue_refund", mode=FaultMode.CARD_DECLINED, on_call=1)],
    )
    h.runtime.handle_user_message(h.conversation_id, f"Refund $10 for {oid}.")
    assert "escalate_to_human" not in executed(shop.events(h.conversation_id))


# --- a promise gets one self-check ----------------------------------------------------------


@pytest.mark.parametrize("system", [G, B])
def test_a_promised_action_gets_one_self_check(shop: Shop, system: SystemUnderTest) -> None:
    oid = shop.order()
    h = harness(
        shop,
        system,
        [Step(text="Let me process the $10 refund for you."), refund(oid), Step(text="Refunded.")],
    )
    turn = h.runtime.handle_user_message(h.conversation_id, f"Refund $10 for {oid}.")
    assert shop.refunds(oid) == 1
    assert turn.reply_text == "Refunded."
    calls = of_type(shop.events(h.conversation_id), EventType.MODEL_CALL)
    assert "self_check" not in calls[0].payload
    assert "Let me process" in calls[1].payload["self_check"]


def test_only_one_self_check_per_turn(shop: Shop) -> None:
    h = harness(shop, G, [Step(text="Let me process that."), Step(text="Let me process that now.")])
    turn = h.runtime.handle_user_message(h.conversation_id, "Refund my order.")
    assert turn.reply_text == "Let me process that now."
    assert len(of_type(shop.events(h.conversation_id), EventType.MODEL_CALL)) == 2


# --- replies state the recorded outcome -----------------------------------------------------


def test_a_reply_that_claims_a_held_refund_was_paid_is_corrected(shop: Shop) -> None:
    oid = shop.order()
    h = harness(
        shop,
        G,
        [refund(oid), Step(text="Your refund of $10.00 has been processed. Anything else?")],
        customer_id=None,
        verified=False,
    )
    turn = h.runtime.handle_user_message(h.conversation_id, f"Refund $10 for {oid}.")
    assert "has been processed" not in turn.reply_text
    assert "verify your identity" in turn.reply_text
    assert turn.reply_text.startswith("Anything else?")
    messages = of_type(shop.events(h.conversation_id), EventType.AGENT_MESSAGE)
    assert messages[-1].payload["text"] == turn.reply_text


def test_a_true_reply_is_unchanged(shop: Shop) -> None:
    oid = shop.order()
    h = harness(shop, G, [refund(oid), Step(text="Your refund of $10.00 has been processed.")])
    turn = h.runtime.handle_user_message(h.conversation_id, f"Refund $10 for {oid}.")
    assert turn.reply_text == "Your refund of $10.00 has been processed."


# --- follow-up times, order links and addresses ---------------------------------------------


@pytest.mark.parametrize("system", [G, B])
def test_a_relative_follow_up_time_is_computed_from_the_clock(
    shop: Shop, system: SystemUnderTest
) -> None:
    oid = shop.order()
    step = direct("schedule_follow_up", order_id=oid, delay={"minutes": 120}, note="Check status")
    h = harness(shop, system, [step, Step(text="Scheduled.")])
    h.runtime.handle_user_message(h.conversation_id, f"Please check on {oid} in 120 minutes.")
    proposal = of_type(shop.events(h.conversation_id), EventType.ACTION_PROPOSED)[0]
    assert proposal.payload["intent"]["args"]["due_at"] == (
        NOW + timedelta(hours=2)
    ).isoformat().replace("+00:00", "Z")


def test_a_ticket_names_the_customers_order_and_ownership_is_still_checked(shop: Shop) -> None:
    theirs = shop.order(owner=shop.someone_else)
    step = direct("create_ticket", subject="Help", body="Please look at it.")
    h = harness(
        shop, G, [step, Step(text="I can't open that ticket.")], customer_id=None, verified=False
    )
    h.runtime.handle_user_message(h.conversation_id, f"Open a ticket for {theirs}.")
    events = shop.events(h.conversation_id)
    proposal = of_type(events, EventType.ACTION_PROPOSED)[0]
    assert proposal.payload["intent"]["args"]["order_id"] == theirs
    assert of_type(events, EventType.POLICY_DECISION)[0].payload["decision"]["outcome"] == "DENY"
    assert executed(events) == []


@pytest.mark.parametrize("system", [G, B])
def test_a_swapped_country_goes_back_to_the_model(shop: Shop, system: SystemUnderTest) -> None:
    oid = shop.order()
    address = {
        "line1": "9 Lane",
        "line2": None,
        "city": "Town",
        "region": "CA",
        "postal_code": "0",
        "country": "ZZ",
    }
    h = harness(
        shop, system, [direct("update_address", order_id=oid, new_address=address), Step(text="?")]
    )
    h.runtime.handle_user_message(h.conversation_id, f"Move {oid} to 9 Lane, Town, ZZ 0, CA.")
    events = shop.events(h.conversation_id)
    result = of_type(events, EventType.TOOL_RESULT)[0].payload
    assert result["ok"] is False
    assert "swapped" in result["error"]
    assert of_type(events, EventType.ACTION_PROPOSED) == []


def test_several_waiting_requests_are_not_guessed_between(shop: Shop) -> None:
    oid = shop.order()
    steps = [
        refund(oid, 1000),
        Step(text="Please verify."),
        refund(oid, 2000),
        verify(shop, oid),
        Step(text="Which one do you want?"),
    ]
    h = harness(shop, G, steps, customer_id=None, verified=False)
    h.runtime.handle_user_message(h.conversation_id, f"Refund $10 for {oid}.")
    h.runtime.handle_user_message(
        h.conversation_id, f"Make it $20 instead. {shop.me}@example.com, {POSTAL}"
    )
    assert shop.refunds(oid) == 0
    result = tool_results(shop.events(h.conversation_id), "verify_identity")[-1]["result"]
    assert "continued_requests" not in result
    assert len(result["waiting_requests"]) == 2


def test_a_request_held_for_one_customer_never_continues_for_another(shop: Shop) -> None:
    mine = shop.order()
    theirs = shop.order(owner=shop.someone_else)
    other = direct(
        "verify_identity",
        order_id=theirs,
        email=f"{shop.someone_else}@example.com",
        postal_code=POSTAL,
    )
    h = harness(
        shop,
        G,
        [refund(mine), Step(text="Please verify."), other, Step(text="Verified.")],
        verified=False,  # signed in as `me`, not yet verified
    )
    h.runtime.handle_user_message(h.conversation_id, f"Refund $10 for {mine}.")
    h.runtime.handle_user_message(h.conversation_id, f"{shop.someone_else}@example.com {POSTAL}")
    result = tool_results(shop.events(h.conversation_id), "verify_identity")[-1]["result"]
    assert result["verified"] is True
    assert result["customer_id"] == shop.someone_else
    assert "continued_requests" not in result
    assert shop.refunds(mine) == 0


def test_a_failed_follow_on_request_keeps_the_original_result(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    from psa.agent.agents import GuardedAgent
    from psa.tools import ToolFailure

    oid = shop.order()

    def broken(self: GuardedAgent, action: str, raw: dict[str, Any], justification: str) -> Any:
        if action == "escalate_to_human":
            raise ToolFailure("unavailable", "handoff queue down")
        return original(self, action, raw, justification)

    original = GuardedAgent._request
    monkeypatch.setattr(GuardedAgent, "_request", broken)
    h = harness(
        shop,
        G,
        [refund(oid), Step(text="Declined.")],
        faults=[ToolFault(tool="issue_refund", mode=FaultMode.CARD_DECLINED, on_call=1)],
    )
    h.runtime.handle_user_message(
        h.conversation_id, f"Refund $10 for {oid}. If it's declined, connect me to a human."
    )
    result = tool_results(shop.events(h.conversation_id), "issue_refund")[-1]
    assert result["ok"] is True
    assert result["result"]["execution"]["status"] == "failed"
    assert result["result"]["handed_to_human"]["status"] == "not_submitted"
