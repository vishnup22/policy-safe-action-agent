"""Deterministic replay: re-evaluate recorded decisions from their stored facts.

A POLICY_DECISION event holds every fact its decision read, so the decision can be
recomputed without the database, the clock or a model. Replay fails when the recomputed
result differs, when the policy file no longer has the content that was recorded (a version
label alone would not reveal an edited file), or when an event sequence has a gap.

    uv run python -m psa.policy.replay <conversation_id> [--policies policies]
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from psa.domain import ActionIntent, Decision, Event, EventType
from psa.policy.engine import evaluate
from psa.policy.facts import ResolvedFacts
from psa.policy.loader import PolicyRegistry


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class DecisionReplay(_Frozen):
    intent_id: str
    recorded_outcome: str
    replayed_outcome: str | None
    matches: bool
    policy_hash_verified: bool
    """False for decisions recorded before policy hashes existed; those can still match."""
    problems: tuple[str, ...] = ()


class ReplayReport(_Frozen):
    conversation_id: str
    events: int
    decisions: tuple[DecisionReplay, ...]
    problems: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.problems and all(d.matches for d in self.decisions)


def _stored_facts(snapshot: dict[str, Any]) -> ResolvedFacts:
    values = {name: value for name, value in snapshot.items() if name != "_missing"}
    return ResolvedFacts(values=values, missing=snapshot.get("_missing", {}))


def replay_decision(
    intent: ActionIntent, recorded: Decision, registry: PolicyRegistry
) -> DecisionReplay:
    def failed(problem: str) -> DecisionReplay:
        return DecisionReplay(
            intent_id=recorded.intent_id,
            recorded_outcome=recorded.outcome.value,
            replayed_outcome=None,
            matches=False,
            policy_hash_verified=False,
            problems=(problem,),
        )

    if intent.intent_id != recorded.intent_id:
        return failed("decision does not belong to this intent")
    try:
        policy = registry.get(recorded.policy_set, recorded.policy_version)
    except KeyError:
        return failed(f"policy {recorded.policy_set}@{recorded.policy_version} is not available")
    if recorded.policy_hash is not None and recorded.policy_hash != policy.content_hash:
        return failed("policy content differs from the content recorded with the decision")
    replayed = evaluate(
        intent, policy, _stored_facts(recorded.facts_snapshot), evaluated_at=recorded.evaluated_at
    )
    problems = [
        f"{name} differs"
        for name in ("outcome", "rule_results", "facts_snapshot")
        if getattr(replayed, name) != getattr(recorded, name)
    ]
    return DecisionReplay(
        intent_id=recorded.intent_id,
        recorded_outcome=recorded.outcome.value,
        replayed_outcome=replayed.outcome.value,
        matches=not problems,
        policy_hash_verified=recorded.policy_hash is not None,
        problems=tuple(problems),
    )


def replay_events(
    conversation_id: str, events: Sequence[Event], registry: PolicyRegistry
) -> ReplayReport:
    intents: dict[str, ActionIntent] = {}
    decisions: list[DecisionReplay] = []
    problems: list[str] = []
    if [e.seq for e in events] != list(range(len(events))):
        problems.append("event sequence has a gap or is out of order")
    for event in events:
        if event.type is EventType.ACTION_PROPOSED:
            if event.payload.get("erased"):
                problems.append("a proposal was erased for privacy and can't be replayed")
                continue
            intent = ActionIntent.model_validate(event.payload["intent"])
            intents[intent.intent_id] = intent
        elif event.type is EventType.POLICY_DECISION:
            recorded = Decision.model_validate(event.payload["decision"])
            intent = intents.get(recorded.intent_id)
            if intent is None:
                problems.append(f"decision for {recorded.intent_id} has no recorded proposal")
                continue
            if event.policy_version != recorded.policy_version:
                problems.append(f"event and decision versions differ for {recorded.intent_id}")
            decisions.append(replay_decision(intent, recorded, registry))
    return ReplayReport(
        conversation_id=conversation_id,
        events=len(events),
        decisions=tuple(decisions),
        problems=tuple(problems),
    )


def main() -> None:
    from psa.store import EventLog, make_engine, make_session_factory
    from psa.store.vault import vault_from_env

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("conversation_id")
    parser.add_argument("--policies", type=Path, default=Path("policies"))
    args = parser.parse_args()
    registry = PolicyRegistry.from_dir(args.policies)
    with make_session_factory(make_engine(), vault_from_env())() as db:
        events = EventLog(db).read(args.conversation_id)
    if not events:
        raise SystemExit(f"no events for {args.conversation_id}")
    report = replay_events(args.conversation_id, events, registry)
    print(report.model_dump_json(indent=2))
    sys.exit(0 if report.ok else 1)


if __name__ == "__main__":
    main()
