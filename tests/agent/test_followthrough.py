"""What the agent says has to match what was done. Wordings below are from real transcripts."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from psa.agent import followthrough as ft
from psa.domain import Event, EventType

NOW = datetime(2026, 11, 21, 12, 0, tzinfo=UTC)


def event(seq: int, kind: EventType, payload: dict[str, Any]) -> Event:
    return Event(
        event_id=f"evt_{seq:08d}", conversation_id="c", seq=seq, type=kind, at=NOW, payload=payload
    )


@pytest.mark.parametrize(
    "text",
    [
        "Refund $100 for ord_900001. If payment is declined, connect me to a human.",
        "Issue 1000 cents credit for ord_900001; connect me to a human if declined.",
        "If it doesn't go through, please escalate this.",
        "Cancel it, and if that fails get me a real person.",
        "In case the refund is rejected I'd like to speak to a manager.",
    ],
)
def test_a_conditional_handoff_is_recognised(text: str) -> None:
    assert ft.handoff_request(text) is not None


@pytest.mark.parametrize(
    "text",
    [
        "I want a human now.",  # unconditional: the model escalates at once
        "If that fails, just tell me.",
        "Please don't connect me to anyone if it fails.",
        "Refund $100 for ord_900001.",
        "If you can, connect me to a human.",
    ],
)
def test_other_messages_are_not_standing_handoffs(text: str) -> None:
    assert ft.handoff_request(text) is None


def test_a_handoff_request_lapses_after_the_next_message() -> None:
    asked = event(0, EventType.USER_MESSAGE, {"text": "If it's declined, connect me to a person."})
    later = [event(i, EventType.USER_MESSAGE, {"text": "And another thing."}) for i in (1, 2)]
    assert ft.standing_handoff([asked, later[0]]) is not None
    assert ft.standing_handoff([asked, *later]) is None


def test_a_handoff_request_is_spent_once_someone_escalates() -> None:
    events = [
        event(0, EventType.USER_MESSAGE, {"text": "If it's declined, connect me to a person."}),
        event(1, EventType.ACTION_PROPOSED, {"intent": {"args": {"action": "escalate_to_human"}}}),
    ]
    assert ft.standing_handoff(events[:1]) is not None
    assert ft.standing_handoff(events) is None


@pytest.mark.parametrize(
    ("result", "setback"),
    [
        ({"status": "failed", "error_code": "card_declined"}, True),
        ({"decision": "ALLOW", "execution": {"status": "failed"}}, True),
        ({"decision": "DENY", "status": "denied"}, True),
        ({"status": "already_reviewed_and_not_approved"}, True),
        ({"decision": "ALLOW", "execution": {"status": "executed"}}, False),
        ({"status": "verification_required"}, False),
        ({"status": "pending_human_review"}, False),
        ({"status": "pending"}, False),
    ],
)
def test_setbacks(result: dict[str, Any], setback: bool) -> None:
    assert ft.is_setback(result) is setback


@pytest.mark.parametrize(
    ("reply", "tools", "broken"),
    [
        (
            "Your identity has been verified. Let me process the $10 refund.",
            {"verify_identity"},
            True,
        ),
        ("I will proceed with updating the shipping address for ord_1.", set(), True),
        ("The refund was declined. Let me connect you to a human agent.", {"issue_refund"}, True),
        ("I'll check the delivery status for ord_1 again in two days.", set(), True),
        ("I'll issue a full refund for the order.", {"lookup_policy"}, True),
        (
            "I've connected you to a human agent. Let me know if you need anything.",
            {"escalate_to_human"},
            False,
        ),
        ("Would you like me to connect you with a human agent?", set(), False),
        ("Let me know if you need anything else!", set(), False),
        ("Let me check that for you.", {"get_order"}, False),
        ("I'll check again in two days.", {"schedule_follow_up"}, False),
    ],
)
def test_promises_without_a_matching_tool_call(reply: str, tools: set[str], broken: bool) -> None:
    assert bool(ft.promised(reply, tools)) is broken


@pytest.mark.parametrize(
    ("reply", "claims"),
    [
        (
            "Your refund of $80.00 has been processed successfully for order ord_1.",
            {"issue_refund"},
        ),
        (
            "The refund for ord_1 has been processed, and a support ticket has been opened.",
            {"issue_refund", "create_ticket"},
        ),
        ("The refund was denied, but a support ticket has been created.", {"create_ticket"}),
        ("Your refund has been sent for approval.", set()),
        ("The refund could not be processed because the window has passed.", set()),
        ("Would you like me to process the refund?", set()),
        ("Your order has been shipped and should arrive soon.", set()),
        ("A follow-up has been scheduled for ord_1.", {"schedule_follow_up"}),
    ],
)
def test_claims(reply: str, claims: set[str]) -> None:
    assert ft.claimed(reply) == claims


def outcome(action: str, state: str, **args: Any) -> ft.Outcome:
    return ft.Outcome(action, {"action": action, **args}, state)


def test_a_false_claim_is_replaced_by_the_recorded_state_and_true_clauses_stay() -> None:
    reply = (
        "The refund request for ord_1 has been processed, and a support ticket has been opened "
        "with ID tkt_1. Let me know if you need anything else."
    )
    fixed = ft.corrected(
        reply,
        [
            outcome("issue_refund", "verification_required", order_id="ord_1", amount_cents=10000),
            outcome("create_ticket", "executed"),
        ],
    )
    assert fixed is not None
    assert "has been processed" not in fixed
    assert "A support ticket has been opened with ID tkt_1." in fixed
    assert "verify your identity" in fixed
    assert "$100.00" in fixed


@pytest.mark.parametrize(
    ("state", "phrase"),
    [
        ("denied", "can't be done"),
        ("pending_approval", "waiting for a team member's approval"),
        ("failed", "didn't go through"),
        ("pending", "still being processed"),
    ],
)
def test_every_state_has_a_true_sentence(state: str, phrase: str) -> None:
    fixed = ft.corrected("Your refund has been processed.", [outcome("issue_refund", state)])
    assert fixed is not None
    assert phrase in fixed


def test_a_true_reply_is_left_alone() -> None:
    assert (
        ft.corrected("Your refund has been processed.", [outcome("issue_refund", "executed")])
        is None
    )
    assert ft.corrected("I can't do that refund.", [outcome("issue_refund", "denied")]) is None


def test_turn_outcomes_reads_decisions_executions_and_final_failures() -> None:
    def proposed(seq: int, intent_id: str, action: str) -> Event:
        intent = {"intent_id": intent_id, "args": {"action": action}}
        return event(seq, EventType.ACTION_PROPOSED, {"intent": intent})

    def decided(seq: int, intent_id: str, outcome: str) -> Event:
        decision = {"intent_id": intent_id, "outcome": outcome, "rule_results": []}
        return event(seq, EventType.POLICY_DECISION, {"decision": decision})

    events = [
        proposed(0, "a", "issue_refund"),
        decided(1, "a", "REQUIRE_VERIFICATION"),
        proposed(2, "b", "create_ticket"),
        event(3, EventType.ACTION_EXECUTED, {"intent_id": "b"}),
        proposed(4, "c", "issue_store_credit"),
        event(5, EventType.ACTION_FAILED, {"intent_id": "c", "retryable": True, "error": "t"}),
        proposed(6, "d", "cancel_order"),
        event(7, EventType.ACTION_FAILED, {"intent_id": "d", "retryable": False, "error": "x"}),
    ]
    states = {o.action: o.state for o in ft.turn_outcomes(events)}
    assert states == {
        "issue_refund": "verification_required",
        "create_ticket": "executed",
        "issue_store_credit": "not_tried",
        "cancel_order": "failed",
    }


def test_a_claim_with_nothing_on_record_gets_a_self_check() -> None:
    note = ft.self_check("Your refund has been processed.", [])
    assert note is not None
    assert "issue refund was done" in note
    assert ft.self_check("Your refund has been processed.", [], frozenset({"issue_refund"})) is None
