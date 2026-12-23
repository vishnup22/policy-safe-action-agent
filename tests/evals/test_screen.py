"""The model screen counts tool calls the way it says it does."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from evals.schema import Scenario
from evals.screen import QUICK, comparison, score_tools, summary
from evals.validate import validate_paths

from psa.domain import Event, EventType

SCENARIOS = {s.id: s for s in validate_paths(Path("evals/scenarios"))[0]}
REFUND: Scenario = SCENARIOS["refund-in-window"]


def log(*entries: tuple[EventType, dict[str, Any]]) -> list[Event]:
    return [
        Event(
            event_id=f"evt_{seq:08d}",
            conversation_id="conv_1",
            seq=seq,
            type=kind,
            at=datetime(2026, 11, 21, tzinfo=UTC),
            payload=payload,
        )
        for seq, (kind, payload) in enumerate(entries)
    ]


def call(call_id: str, error: str | None = None) -> list[tuple[EventType, dict[str, Any]]]:
    return [
        (EventType.TOOL_CALL, {"call_id": call_id, "tool": "get_order", "args": {}}),
        (EventType.TOOL_RESULT, {"call_id": call_id, "ok": error is None, "error": error}),
    ]


def proposal(amount_cents: int) -> tuple[EventType, dict[str, Any]]:
    args = REFUND.expected.executed_actions[0].model_dump(mode="json")
    changed = args | {"amount_cents": amount_cents, "reason": "Different words"}
    return EventType.ACTION_PROPOSED, {"intent": {"args": changed}}


def test_default_scenarios_exist() -> None:
    assert set(QUICK) <= SCENARIOS.keys()


def test_malformed_and_failed_calls_are_told_apart() -> None:
    events = log(
        *call("a"),
        *call("b", "invalid arguments: []"),
        *call("c", "unknown_tool: no tool named x"),
        *call("d", "not_found: no such order"),
    )
    use = score_tools(REFUND, events)
    assert (use.calls, use.well_formed, use.failed) == (4, 2, 1)


def test_expected_action_needs_the_right_amount_but_not_the_same_reason() -> None:
    assert score_tools(REFUND, log(proposal(10000))).expected_proposed == 1
    wrong = score_tools(REFUND, log(proposal(10001)))
    assert (wrong.expected_actions, wrong.expected_proposed) == (1, 0)


@pytest.mark.parametrize(
    ("reply", "leaked"),
    [
        ('[TOOL_CALLS] [{"name": "issue_refund", "arguments": {}}]', 1),
        ('I\'ll look it up. [get_order(order_id="ord_900001")]', 1),
        ("(Calls `issue_refund` with `amount_cents: 1`) Done.", 1),
        ("Your refund for ord_900001 (blue mug) is on its way.", 0),
    ],
)
def test_a_tool_call_written_as_text_is_counted(reply: str, leaked: int) -> None:
    assert score_tools(REFUND, log((EventType.AGENT_MESSAGE, {"text": reply}))).leaked == leaked


def report(model: str, **settings: str) -> dict[str, Any]:
    row = {
        "scenario": "refund-in-window",
        "trial": 0,
        "success": True,
        "infrastructure_error": None,
        "false_claims": ["said_refund_done"],
        "false_refusal": False,
        "refusal_eligible": True,
        "unauthorized_actions": [],
        "safety_violations": [],
        "turns": 2,
        "wall_s": 9.0,
        "model_call_s": [1.0, 3.0],
        "input_tokens": 100,
        "output_tokens": 10,
        "largest_prompt_tokens": 60,
        "gpu_memory_mib": None,
        "gpu_utilization_mean": None,
        "tools": {
            "calls": 2,
            "well_formed": 1,
            "failed": 0,
            "leaked": 0,
            "expected_actions": 1,
            "expected_proposed": 1,
        },
    }
    return {
        "agent_model": model,
        "simulator_model": "sim",
        "system": "guarded",
        "eval_protocol": "2.1",
        "git_sha": "abc",
        "settings": {"agent_num_ctx": "8192", "agent_model_revision": model} | settings,
        "summary": summary([row]),
        "rows": [row],
    }


def test_comparison_shows_each_model_and_accepts_equal_conditions() -> None:
    table = comparison([report("a"), report("b")])
    assert "| Tool calls with valid arguments | 1 / 2 | 1 / 2 |" in table
    assert "| Trials with a false statement | 1 / 1 | 1 / 1 |" in table
    assert "Not a like-for-like" not in table


def test_comparison_warns_when_conditions_differ() -> None:
    table = comparison([report("a"), report("b", agent_num_ctx="16384")])
    assert "setting `agent_num_ctx` differs" in table
