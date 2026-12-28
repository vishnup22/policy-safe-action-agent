"""A small business: one tenant, a synthetic world and an autonomous runner."""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from random import Random
from typing import Any
from unittest.mock import patch

from evals.runner.database import apply_migrations
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from psa.autonomy import AutonomousRunner, ObjectiveConfig, create_objective
from psa.clock import SimulatedClock
from psa.domain import Event
from psa.executor import ActionService, Executor
from psa.llm import LLMClient
from psa.runtime.factory import default_registry
from psa.seed import generate_world
from psa.seed.business import load_business_data
from psa.seed.loader import load_world
from psa.store import EventLog, tenant_sessions
from psa.store.platform import Autonomy, TenantRow, TenantStatus, TreatmentRow
from psa.tools import SimulatedStripe
from psa.tools.messages import SimulatedMessages
from tests.policy.helpers import NOW


def add_tenant(sessions: sessionmaker[Session], autonomy: Autonomy = Autonomy.LIVE) -> str:
    tenant_id = f"t_{secrets.token_hex(4)}"
    with sessions.begin() as db:
        db.add(
            TenantRow(
                tenant_id=tenant_id,
                name="Test",
                status=TenantStatus.ACTIVE,
                autonomy=autonomy,
                policies={},
                settings={},
                created_at=NOW,
            )
        )
    return tenant_id


@dataclass
class Business:
    sessions: sessionmaker[Session]
    llm: LLMClient | None = None
    clock: SimulatedClock = field(default_factory=lambda: SimulatedClock(NOW))
    messages: SimulatedMessages = field(default_factory=SimulatedMessages)

    def __post_init__(self) -> None:
        executor = Executor(
            self.clock, gateways={"messages": self.messages, "payments": SimulatedStripe()}
        )
        self.runner = AutonomousRunner(
            self.sessions,
            self.clock,
            ActionService(executor),
            default_registry(),
            llm=self.llm,
            rng=Random(7),
        )

    objectives: int = field(default=0, init=False)

    def objective(self, *workflows: str, **config: Any) -> str:
        """Objective ids are fixed per test, not random.

        Holdout assignment is a hash of the objective id and the subject, so a random id made
        holdout tests pass or fail by chance (for example no holdout among 15 subjects at a
        30% rate, about 1 run in 200). Each schema is fresh, so fixed ids can't collide.
        """
        self.objectives += 1
        fixed = f"obj_test{self.objectives:08d}"
        with (
            self.sessions.begin() as db,
            patch("psa.autonomy.objectives.new_id", return_value=fixed),
        ):
            return create_objective(
                db,
                self.clock,
                name="Improve results",
                config=ObjectiveConfig(workflows=workflows or ("retention",), **config),
                created_by="test",
            ).objective_id

    def treatments(self, objective_id: str) -> list[TreatmentRow]:
        with self.sessions() as db:
            return list(
                db.scalars(
                    select(TreatmentRow)
                    .where(TreatmentRow.objective_id == objective_id)
                    .order_by(TreatmentRow.subject_key)
                )
            )

    def events(self, conversation_id: str) -> list[Event]:
        with self.sessions() as db:
            return EventLog(db).read(conversation_id)

    def tenant(self, **values: Any) -> None:
        with self.sessions.begin() as db:
            row = db.scalars(select(TenantRow)).one()
            for name, value in values.items():
                setattr(row, name, value)


def fresh_business(schemas: Any, llm: LLMClient | None = None) -> Business:
    """Synthetic ids repeat between worlds, so each business needs its own schema."""
    from psa.store import make_session_factory

    engine = schemas.create(migrate=False)
    apply_migrations(engine)
    sessions = make_session_factory(engine)
    scoped = tenant_sessions(sessions, add_tenant(sessions))
    world = generate_world(42, NOW)
    with scoped.begin() as db:
        load_world(world, db)
        load_business_data(world, db, seed=42, now=NOW)
    return Business(scoped, llm)
