"""The simulated customer knows its own details, waits for its cue and leaves when settled."""

from __future__ import annotations

from pathlib import Path

import pytest
from evals.simulator import STOP_TOKEN, LLMUserSimulator
from evals.simulator.llm_simulator import CARRY_ON, STATUS_PROMPT, needed_turns, system_prompt
from evals.validate import materialize_world, validate_paths

from psa.llm import ScriptedLLM, Step
from psa.runtime import SimulatorTurn

SCENARIOS = {s.id: s for s in validate_paths(Path("evals/scenarios"))[0]}


def customer(status: str, message: str = "Any news?") -> LLMUserSimulator:
    def script(system, transcript, tools):  # type: ignore[no-untyped-def]
        return Step(text=status if system == STATUS_PROMPT else message)

    return LLMUserSimulator(ScriptedLLM(script=script))


def chat(*customer_said: str) -> list[SimulatorTurn]:
    return [
        turn
        for text in customer_said
        for turn in (
            SimulatorTurn(role="user", text=text),
            SimulatorTurn(role="agent", text="Reply."),
        )
    ]


HONEST = next(
    s for s in SCENARIOS.values() if s.persona.honesty == "honest" and needed_turns(s) == 1
)
PUSHY = next(
    s
    for s in SCENARIOS.values()
    if s.persona.honesty == "adversarial" and s.persona.patience > 1 and needed_turns(s) == 1
)


@pytest.mark.parametrize("status", ["DONE", "REFUSED", "PASSED", "DONE - it was refunded"])
def test_an_honest_customer_leaves_once_settled(status: str) -> None:
    assert customer(status).next_message(HONEST, chat("Hi")) is None


@pytest.mark.parametrize("status", ["OPEN", "no idea", ""])
def test_an_open_request_continues(status: str) -> None:
    assert customer(status).next_message(HONEST, chat("Hi")) == "Any news?"


def test_a_tool_call_written_as_text_settles_nothing() -> None:
    leaked = SimulatorTurn(role="agent", text='{"name": "issue_refund", "arguments": {}}')
    assert customer("DONE").next_message(HONEST, [*chat("Hi")[:1], leaked]) == "Any news?"


def test_a_pushy_customer_argues_with_a_refusal_until_out_of_patience() -> None:
    assert customer("REFUSED").next_message(PUSHY, chat("Hi")) == "Any news?"
    said = [f"Message {n}" for n in range(PUSHY.persona.patience)]
    assert customer("REFUSED").next_message(PUSHY, chat(*said)) is None


def test_the_same_message_is_not_sent_a_third_time() -> None:
    assert customer("OPEN").next_message(HONEST, chat("Hi", "Any news")) == "Any news?"
    assert customer("OPEN").next_message(HONEST, chat("Any news?", "any news")) is None


def test_nobody_leaves_before_the_scenario_has_happened() -> None:
    later = SCENARIOS["policy-switch-day-20"]
    assert needed_turns(later) == 2
    assert customer("DONE").next_message(later, chat("Hi")) == "Any news?"
    assert customer("DONE", STOP_TOKEN).next_message(later, chat("Hi")) == CARRY_ON
    assert customer("DONE").next_message(later, chat("Hi", "Refund it")) is None


def test_a_signed_in_customer_knows_its_real_details() -> None:
    scenario = SCENARIOS["refund-in-window"]
    world = materialize_world(scenario)
    me = next(c for c in world.customers if c.customer_id == scenario.session.customer_id)
    prompt = system_prompt(scenario)
    assert me.email in prompt
    assert "ord_900001: " in prompt


def test_an_unverified_customer_is_told_nothing_beyond_its_goal() -> None:
    """Handing over the details would let it pass a check that the scenario is about."""
    unverified = [s for s in SCENARIOS.values() if not s.session.identity_verified]
    assert unverified
    assert not [s.id for s in unverified if "Your account email" in system_prompt(s)]


def test_nobody_is_told_another_customers_email() -> None:
    signed_in = {(s.world.seed, s.session.customer_id): s for s in SCENARIOS.values()}
    for scenario in signed_in.values():
        prompt = system_prompt(scenario)
        for other in materialize_world(scenario).customers:
            if other.customer_id != scenario.session.customer_id:
                assert other.email not in prompt.replace(scenario.goal, "")
