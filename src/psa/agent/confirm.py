"""After a refusal, changed details need the customer's word before they are tried again.

A model that is refused may "fix" the request itself: a refused address in Canada comes back
as one in the US, a refund over the approval limit comes back one cent lower. Policy can only
judge the new request, which looks fine. So a different request for the same record waits until
the customer has sent another message. This shows that the customer had the chance to answer,
not what they said: the new request still goes through policy like any other.
"""

from __future__ import annotations

from collections.abc import Sequence

from psa.core.registry import DomainPack
from psa.domain import ActionIntent, DecisionOutcome, Event, EventType


def changed_after_refusal(
    events: Sequence[Event], intent: ActionIntent, pack: DomainPack
) -> ActionIntent | None:
    """The refused request that `intent` alters without the customer having spoken since."""
    spec = pack.actions[intent.action]
    resource = spec.resource(intent.args)
    if resource is None:
        return None
    # An MCP client has no customer messages to wait for; policy still applies to it.
    if not any(e.type is EventType.USER_MESSAGE for e in events):
        return None
    proposed: dict[str, ActionIntent] = {}
    refused: ActionIntent | None = None
    for event in events:
        if event.type is EventType.USER_MESSAGE:
            refused = None
        elif event.type is EventType.ACTION_PROPOSED:
            earlier = ActionIntent.model_validate(event.payload["intent"])
            proposed[earlier.intent_id] = earlier
        elif event.type is EventType.POLICY_DECISION:
            decision = event.payload["decision"]
            earlier = proposed.get(decision["intent_id"])
            if (
                earlier is not None
                and decision["outcome"] != DecisionOutcome.ALLOW
                and earlier.action == intent.action
                and spec.resource(earlier.args) == resource
            ):
                refused = earlier
    # The key covers every business argument and leaves out the wording of the reason.
    if refused is None or refused.idempotency_key == intent.idempotency_key:
        return None
    return refused
