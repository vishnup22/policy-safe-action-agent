"""A second business, appointments, built only from public contracts.

Nothing in `src/` knows about it. If this file needs a change in core code, the core has
stopped being domain-independent.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any, Literal

import pytest
from sqlalchemy import Column, MetaData, String, Table, insert, select, update
from sqlalchemy.orm import Session, sessionmaker

from psa.autonomy import AutonomousRunner, ObjectiveConfig, create_objective
from psa.clock import SimulatedClock
from psa.core.registry import ActionSpec, DomainPack, Json, register_domain
from psa.core.workflow import Option, Subject, Workflow
from psa.domain import ActionArgsBase, ActionIntent, DecisionOutcome
from psa.executor import ActionService, ExecutionStatus, Executor
from psa.policy import PolicyRegistry
from psa.policy.facts import FactContext, FactSpec, FactType
from psa.policy.loader import parse_policy
from psa.policy.replay import replay_events
from psa.store import EventLog, tenant_sessions
from psa.tools.context import ToolContext, Workspace
from tests.autonomy.helpers import add_tenant
from tests.policy.helpers import NOW
from tests.store.conftest import SchemaFactory

pytestmark = pytest.mark.db

slots = Table(
    "appointment_slots",
    MetaData(),
    Column("slot_id", String, primary_key=True),
    Column("status", String),
)


class BookSlotArgs(ActionArgsBase):
    action: Literal["book_slot"] = "book_slot"
    slot_id: str


class SendReminderArgs(ActionArgsBase):
    action: Literal["remind_slot"] = "remind_slot"
    slot_id: str


class Calendar:
    def __init__(self, db: Session) -> None:
        self.db = db

    def status(self, slot_id: str) -> str | None:
        return self.db.scalar(select(slots.c.status).where(slots.c.slot_id == slot_id))


def _set(status: str) -> Any:
    def apply(ctx: ToolContext, intent: ActionIntent, _receipt: Json | None) -> Json:
        slot_id = getattr(intent.args, "slot_id")  # noqa: B009
        ctx.db.execute(update(slots).where(slots.c.slot_id == slot_id).values(status=status))
        return {"slot_id": slot_id, "status": status}

    return apply


def _status(ctx: FactContext) -> str:
    return ctx.source.status(getattr(ctx.intent.args, "slot_id")) or "unknown"  # noqa: B009


def _find(db: Session, _now: datetime, limit: int) -> Sequence[Subject]:
    booked = db.scalars(select(slots.c.slot_id).where(slots.c.status == "booked").limit(limit))
    return [
        Subject(s, (Option("remind", "Send a reminder", SendReminderArgs(slot_id=s)),))
        for s in booked
    ]


register_domain(
    DomainPack(
        name="appointments",
        actions={
            "book_slot": ActionSpec(
                BookSlotArgs,
                "Book a free slot.",
                apply=_set("booked"),
                resource=lambda args: f"slot:{getattr(args, 'slot_id')}",  # noqa: B009
            ),
            "remind_slot": ActionSpec(
                SendReminderArgs, "Remind about a booked slot.", apply=_set("reminded")
            ),
        },
        facts={
            "slot.status": FactSpec("slot.status", FactType.STR, "Current state", _status),
        },
        reason_codes=frozenset({"SLOT_NOT_FREE", "MISSING_FACT", "NO_APPLICABLE_RULE"}),
        fact_source=Calendar,
        workflows={
            "reminders": Workflow("reminders", "Remind", "no_shows", (), _find, ("remind",))
        },
    )
)

POLICY = parse_policy(
    """
schema_version: 1
policy_set: clinic
version: "2026.01.01-1"
domain: appointments
description: Booking rules for a fictional clinic
rules:
  - id: SLOT_FREE
    description: Only free slots can be booked
    applies_to: [book_slot]
    when: { fact: slot.status, op: eq, value: free }
    then: { decision: ALLOW, reason: SLOT_NOT_FREE }
    else: { decision: DENY, reason: SLOT_NOT_FREE }
  - id: REMIND_BOOKED
    description: Only booked slots get reminders
    applies_to: [remind_slot]
    when: { fact: slot.status, op: eq, value: booked }
    else: { decision: DENY, reason: SLOT_NOT_FREE }
"""
)
REGISTRY = PolicyRegistry([POLICY])


@pytest.fixture
def sessions(schemas: SchemaFactory) -> sessionmaker[Session]:
    from psa.store import make_session_factory

    engine = schemas.create()
    slots.metadata.create_all(engine)
    admin = make_session_factory(engine)
    with admin.begin() as db:
        db.connection().exec_driver_sql("GRANT ALL ON appointment_slots TO psa_app")
        db.execute(
            insert(slots),
            [{"slot_id": s, "status": t} for s, t in (("a", "free"), ("b", "booked"))],
        )
    return tenant_sessions(admin, add_tenant(admin))


def test_bookings_go_through_the_same_policy_and_executor(
    sessions: sessionmaker[Session],
) -> None:
    clock = SimulatedClock(NOW)
    with sessions.begin() as db:
        conversation = EventLog(db).start_conversation(at=NOW)
    ws = Workspace(sessions, clock, conversation, POLICY)
    service = ActionService(Executor(clock))

    def book(slot_id: str, n: int):  # type: ignore[no-untyped-def]
        return service.submit(
            ws,
            ActionIntent(
                intent_id=f"int_booking{n}",
                conversation_id=conversation,
                customer_id=None,
                args=BookSlotArgs(slot_id=slot_id),
                justification="test",
                proposed_at=NOW,
                idempotency_key=f"booking-{slot_id}-{n}",
            ),
        )

    done, repeated = book("a", 1), book("a", 2)
    assert done.execution is not None
    assert done.execution.status is ExecutionStatus.EXECUTED
    assert repeated.decision is not None
    assert repeated.decision.outcome is DecisionOutcome.DENY
    with sessions() as db:
        events = EventLog(db).read(conversation)
    assert replay_events(conversation, events, REGISTRY).ok


def test_autonomous_runs_work_on_it_too(sessions: sessionmaker[Session]) -> None:
    clock = SimulatedClock(NOW)
    config = ObjectiveConfig(
        domain="appointments", policy_set="clinic", workflows=("reminders",), holdout_rate=0
    )
    with sessions.begin() as db:
        objective = create_objective(
            db, clock, name="Fewer no-shows", config=config, created_by="t"
        )
    runner = AutonomousRunner(sessions, clock, ActionService(Executor(clock)), REGISTRY)
    report = runner.run(objective.objective_id, requested_by="t")
    assert report.results == {"executed": 1}
    with sessions() as db:
        assert Calendar(db).status("b") == "reminded"
