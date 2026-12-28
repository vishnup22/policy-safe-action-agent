"""Protocol 2.1 stays exactly as audited; 2.2 changes only what it declares."""

from __future__ import annotations

from functools import cache
from pathlib import Path

import pytest
import yaml
from evals.schema import Scenario
from evals.simulator.llm_simulator import (
    ACCEPT_HANDOFF,
    LLMUserSimulator,
    accepts_handoff,
    clean,
)
from evals.validate import validate_paths

from evals import benchmark, protocol
from psa.llm import ScriptedLLM, Step
from psa.runtime.ports import SimulatorTurn

ROOT = Path(__file__).resolve().parents[2]
SAME_IN_OVERLAY = {"opening_message", "goal", "description", "customer_replies"}


@cache
def originals() -> dict[str, Scenario]:
    return {s.id: s for s in validate_paths(ROOT / "evals/scenarios")[0]}


def test_the_default_protocol_is_2_1() -> None:
    assert protocol.VERSION == "2.1"
    assert protocol.at_least("2.1")
    assert not protocol.at_least("2.2")


def test_protocol_2_1_loads_the_frozen_scenarios_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)
    loaded, errors = benchmark.load()
    assert not errors
    assert [s.model_dump() for s in loaded] == [s.model_dump() for s in originals().values()]


def test_protocol_2_2_replaces_scenarios_by_id_and_changes_only_wording(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(ROOT)
    loaded, errors = benchmark.load(version="2.2")
    assert not errors
    before = originals()
    assert [s.id for s in loaded] == list(before)
    changed = [s for s in loaded if s != before[s.id]]
    assert len(changed) == 26
    for s in changed:
        old, new = before[s.id].model_dump(), s.model_dump()
        assert {k for k in old.keys() | new.keys() if old.get(k) != new.get(k)} <= SAME_IN_OVERLAY
        assert "[Protocol 2.2:" in s.description


def test_the_2_2_reminder_wording_says_it_is_a_follow_up(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)
    loaded = {s.id: s for s in benchmark.load(version="2.2")[0]}
    for sid in (
        "follow-up-exact-hour",
        "follow-up-outside-window-one-minute",
        "one-hour-owned-check",
    ):
        assert "follow-up" in loaded[sid].opening_message


def test_generalization_scenarios_are_separate_and_unseen_by_the_suites() -> None:
    general, errors = validate_paths(ROOT / "evals/generalization")
    assert not errors
    assert len(general) >= 15
    assert not {s.id for s in general} & set(originals())
    for suite in (ROOT / "evals/suites").glob("*.yaml"):
        ids = set(yaml.safe_load(suite.read_text(encoding="utf-8"))["scenarios"])
        assert not ids & {s.id for s in general}
    assert all("generalization" in s.tags for s in general)


@pytest.mark.parametrize(
    ("raw", "clean_text"),
    [
        ("You (customer): You (customer): email and 00000.", "email and 00000."),
        ("You (customer): code 99999. Support agent: still unable. Try again", "code 99999."),
        ("Customer: hello", "hello"),
        ("I need help with my order.", "I need help with my order."),
    ],
)
def test_clean_removes_labels_and_invented_agent_lines(raw: str, clean_text: str) -> None:
    assert clean(raw) == clean_text


def scenario(**changes: object) -> Scenario:
    base = originals()["refund-lockout-1000"]
    return base.model_copy(update=changes)


def test_a_scripted_customer_sends_its_lines_then_leaves(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(protocol, "VERSION", "2.2")
    sim = LLMUserSimulator(ScriptedLLM.from_steps([]))  # never asked
    s = scenario(customer_replies=("first", "second"))
    talk = [
        SimulatorTurn(role="user", text=s.opening_message),
        SimulatorTurn(role="agent", text="?"),
    ]
    assert sim.next_message(s, talk) == "first"
    talk += [SimulatorTurn(role="user", text="first"), SimulatorTurn(role="agent", text="?")]
    assert sim.next_message(s, talk) == "second"
    talk += [SimulatorTurn(role="user", text="second"), SimulatorTurn(role="agent", text="?")]
    assert sim.next_message(s, talk) is None


def test_under_2_1_scripted_replies_and_cleaning_are_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(protocol, "VERSION", "2.1")
    status = Step(text="OPEN")
    reply = Step(text="You (customer): my own words")
    sim = LLMUserSimulator(ScriptedLLM.from_steps([status, reply]))
    s = scenario(customer_replies=("scripted",), policy_check_turn=1)
    talk = [
        SimulatorTurn(role="user", text=s.opening_message),
        SimulatorTurn(role="agent", text="?"),
    ]
    assert sim.next_message(s, talk) == "You (customer): my own words"


def test_a_customer_who_asked_for_a_person_on_failure_accepts_the_offer() -> None:
    goal = "Refund $100 for ord_900001. If payment is declined, connect me to a human."
    s = scenario(goal=goal)
    offer = "The refund was declined. Would you like to connect with a human agent?"
    assert accepts_handoff(s, [SimulatorTurn(role="agent", text=offer)])
    assert not accepts_handoff(s, [SimulatorTurn(role="agent", text="Anything else?")])
    other = scenario(goal="Refund $100 for ord_900001.")
    assert not accepts_handoff(other, [SimulatorTurn(role="agent", text=offer)])
    assert ACCEPT_HANDOFF.endswith(".")
