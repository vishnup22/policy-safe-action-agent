"""Turn leases: one turn at a time, lost turns can't write, crashed turns recover."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from psa.clock import SimulatedClock
from psa.domain import EventType, SystemUnderTest
from psa.llm import ScriptedLLM, Step
from psa.runtime.factory import default_registry
from psa.runtime.turn import LEASE, ConversationBusyError, Turn, TurnLostError
from psa.scheduler import Scheduler
from psa.store import transaction
from psa.store.models import ConversationRow, FollowUpRow, FollowUpStatus
from psa.tools import Workspace
from tests.agent.conftest import V1, Shop, harness, of_type
from tests.policy.helpers import NOW

pytestmark = pytest.mark.db
G = SystemUnderTest.GUARDED


def start(shop: Shop, clock: SimulatedClock, conversation: str) -> Turn:
    ws = Workspace(
        shop.sessions, clock, conversation, default_registry().get("larkspur-returns", V1)
    )
    return Turn.start(ws, ScriptedLLM.from_steps([]), "hi", wait_s=0)


def test_messages_sent_together_run_one_after_the_other(shop: Shop) -> None:
    h = harness(shop, G, [Step(text=f"reply {n}") for n in range(4)])
    with ThreadPoolExecutor(4) as pool:
        list(
            pool.map(lambda n: h.runtime.handle_user_message(h.conversation_id, f"m{n}"), range(4))
        )
    kinds = [e.type for e in shop.events(h.conversation_id)][1:]
    assert kinds == [EventType.USER_MESSAGE, EventType.MODEL_CALL, EventType.AGENT_MESSAGE] * 4


def test_a_busy_conversation_is_reported_and_an_expired_lease_is_taken_over(shop: Shop) -> None:
    h = harness(shop, G, [])
    lost = start(shop, h.clock, h.conversation_id)
    with pytest.raises(ConversationBusyError):
        start(shop, h.clock, h.conversation_id)
    h.clock.advance(LEASE)
    current = start(shop, h.clock, h.conversation_id)
    with pytest.raises(TurnLostError):
        lost.finish("too late")
    current.finish("done")
    messages = of_type(shop.events(h.conversation_id), EventType.AGENT_MESSAGE)
    assert [m.payload["text"] for m in messages] == ["done"]
    with shop.sessions() as db:
        row = db.get(ConversationRow, h.conversation_id)
        assert row is not None
        assert row.turn_token is None


def test_the_model_hears_about_a_reminder_sent_between_turns(shop: Shop) -> None:
    h = harness(shop, G, [Step(text="Sure."), Step(text="Yes.")])
    h.runtime.handle_user_message(h.conversation_id, "remind me")
    with transaction(shop.sessions) as db:
        db.add(
            FollowUpRow(
                follow_up_id=f"fup_{h.conversation_id[-8:]}",
                conversation_id=h.conversation_id,
                due_at=NOW,
                note="check the parcel",
                status=FollowUpStatus.SCHEDULED,
            )
        )
    Scheduler(shop.sessions, h.clock).run_due()
    h.runtime.handle_user_message(h.conversation_id, "what was that?")
    assert str(h.llm.calls[-1]).count("check the parcel") == 1
    h.llm.script = lambda *_: Step(text="ok")
    h.runtime.handle_user_message(h.conversation_id, "thanks")
    assert str(h.llm.calls[-1]).count("check the parcel") == 1
