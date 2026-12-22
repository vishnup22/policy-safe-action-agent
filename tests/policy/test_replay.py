"""Recorded decisions replay exactly; edits to policy, facts or outcome are detected."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from psa.domain import ActionIntent, Decision, DecisionOutcome, Event, EventType
from psa.policy import PolicyRegistry, decide
from psa.policy.replay import replay_decision, replay_events
from tests.policy.helpers import (
    NOW,
    POLICY_ROOT,
    REGISTRY,
    FakeSource,
    SimulatedClock,
    cancel,
    escalate,
    follow_up,
    item,
    order,
    refund,
    session,
    store_credit,
    ticket,
    update_address,
)

INTENTS: list[Callable[[], ActionIntent]] = [
    refund,
    lambda: refund(20001),
    lambda: refund(order_id="ord_missing1"),
    lambda: refund(100, skus=("LG-NOPE-000",)),
    store_credit,
    lambda: store_credit(5001),
    cancel,
    update_address,
    ticket,
    escalate,
    follow_up,
]


def recorded(intent: ActionIntent, version: str, *, verified: bool = True) -> Decision:
    decision = decide(
        intent,
        REGISTRY.get("larkspur-returns", version),
        session=session(verified=verified),
        source=FakeSource.with_(order(items=(item(price=25000),))),
        clock=SimulatedClock(NOW),
    )
    # What the event log stores and returns.
    return Decision.model_validate_json(decision.model_dump_json())


@pytest.mark.parametrize("version", [p.version for p in REGISTRY.all()])
@pytest.mark.parametrize("verified", [True, False])
@pytest.mark.parametrize("build", INTENTS)
def test_every_decision_replays_exactly(
    build: Callable[[], ActionIntent], verified: bool, version: str
) -> None:
    intent = build()
    result = replay_decision(intent, recorded(intent, version, verified=verified), REGISTRY)
    assert result.matches, result.problems
    assert result.policy_hash_verified


def test_edited_policy_file_is_detected(tmp_path: Path) -> None:
    folder = tmp_path / "larkspur-returns"
    folder.mkdir()
    source = POLICY_ROOT / "larkspur-returns" / "2026.11.21-1.yaml"
    text = source.read_text(encoding="utf-8")
    edited = text.replace("value: 20000 }", "value: 90000 }")
    assert edited != text
    (folder / source.name).write_text(edited, encoding="utf-8")
    intent = refund()
    result = replay_decision(
        intent, recorded(intent, "2026.11.21-1"), PolicyRegistry.from_dir(tmp_path)
    )
    assert not result.matches
    assert "policy content differs" in result.problems[0]


def test_policy_hash_ignores_comments() -> None:
    from psa.policy import parse_policy

    path = POLICY_ROOT / "larkspur-returns" / "2026.11.21-1.yaml"
    text = path.read_text(encoding="utf-8")
    assert parse_policy("# note\n" + text).content_hash == parse_policy(text).content_hash


def test_tampered_facts_or_outcome_are_detected() -> None:
    intent = refund(20001)
    decision = recorded(intent, "2026.11.21-1")
    assert decision.outcome is DecisionOutcome.REQUIRE_APPROVAL
    outcome = decision.model_copy(update={"outcome": DecisionOutcome.ALLOW})
    assert "outcome differs" in replay_decision(intent, outcome, REGISTRY).problems
    facts = {**decision.facts_snapshot, "intent.amount_cents": 100}
    altered = decision.model_copy(update={"facts_snapshot": facts})
    assert "outcome differs" in replay_decision(intent, altered, REGISTRY).problems


def _events(intent: ActionIntent, decision: Decision) -> list[Event]:
    def event(seq: int, kind: EventType, payload: dict[str, object]) -> Event:
        return Event(
            event_id=f"evt_replay{seq:04d}",
            conversation_id="conv_test",
            seq=seq,
            type=kind,
            at=NOW,
            policy_version=decision.policy_version if seq == 1 else None,
            payload=payload,
        )

    return [
        event(0, EventType.ACTION_PROPOSED, {"intent": intent.model_dump(mode="json")}),
        event(1, EventType.POLICY_DECISION, {"decision": decision.model_dump(mode="json")}),
    ]


def test_conversation_replay_reports_gaps_and_orphans() -> None:
    intent = refund()
    events = _events(intent, recorded(intent, "2026.11.21-1"))
    assert replay_events("conv_test", events, REGISTRY).ok
    orphan = replay_events("conv_test", events[1:], REGISTRY)
    assert not orphan.ok
    assert len(orphan.problems) == 2  # sequence gap and missing proposal


def test_decisions_without_a_hash_still_replay_but_say_so() -> None:
    intent = refund()
    old = recorded(intent, "2026.11.21-1").model_copy(update={"policy_hash": None})
    result = replay_decision(intent, old, REGISTRY)
    assert result.matches
    assert not result.policy_hash_verified
