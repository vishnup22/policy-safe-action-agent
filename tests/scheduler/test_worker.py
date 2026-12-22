"""One worker pass does every job, for every tenant, and one failure stops nothing else."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from psa.autonomy import ObjectiveConfig, create_objective
from psa.clock import SimulatedClock
from psa.integrations.external import External
from psa.runtime.factory import default_registry
from psa.scheduler.worker import Worker
from psa.store import make_session_factory, tenant_sessions
from psa.store.platform import OfferRow, OfferStatus, RunRow
from psa.store.platform import OutcomeRow as Outcome
from psa.tools import SimulatedStripe
from psa.tools.messages import SimulatedMessages
from tests.autonomy.helpers import add_tenant, load_business_data, load_world
from tests.policy.helpers import NOW
from tests.store.conftest import SchemaFactory

pytestmark = pytest.mark.db


def setup(schemas: SchemaFactory) -> tuple[Worker, sessionmaker[Session], str]:
    from psa.seed import generate_world

    sessions = make_session_factory(schemas.create())
    tenant = add_tenant(sessions)
    scoped = tenant_sessions(sessions, tenant)
    world = generate_world(42, NOW)
    with scoped.begin() as db:
        load_world(world, db)
        load_business_data(world, db, seed=42, now=NOW)
    external = External(SimulatedStripe(), SimulatedMessages())
    return Worker(sessions, SimulatedClock(NOW), default_registry(), external), scoped, tenant


def objective(scoped: sessionmaker[Session], **config: object) -> str:
    settings = ObjectiveConfig.model_validate({"workflows": ["retention"], **config})
    with scoped.begin() as db:
        return create_objective(
            db, SimulatedClock(NOW), name="Win back", config=settings, created_by="test"
        ).objective_id


def test_scheduled_objectives_run_when_due_and_not_before(schemas: SchemaFactory) -> None:
    worker, scoped, _ = setup(schemas)
    objective(scoped, interval_hours=24, subjects_per_run=5)
    manual = objective(scoped, subjects_per_run=5)

    def runs() -> list[str]:
        with scoped() as db:
            return list(db.scalars(select(RunRow.objective_id)))

    list(worker.run_once())
    assert len(runs()) == 1
    list(worker.run_once())
    assert len(runs()) == 1
    assert isinstance(worker.clock, SimulatedClock)
    worker.clock.advance(timedelta(hours=25))
    list(worker.run_once())
    assert len(runs()) == 2
    assert manual not in runs()


def test_offers_expire_and_simulated_outcomes_are_labelled(schemas: SchemaFactory) -> None:
    worker, scoped, _ = setup(schemas)
    objective(scoped, interval_hours=24 * 365, subjects_per_run=20)
    list(worker.run_once())
    assert isinstance(worker.clock, SimulatedClock)
    worker.clock.advance(timedelta(days=60))
    lines = list(worker.run_once())
    assert any("outcomes closed=" in line for line in lines)
    with scoped() as db:
        assert set(db.scalars(select(OfferRow.status))) == {OfferStatus.EXPIRED}
        outcomes = list(db.scalars(select(Outcome.simulated)))
    assert outcomes
    assert all(outcomes)


def test_one_failing_job_does_not_stop_the_rest(
    schemas: SchemaFactory, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    worker, scoped, _ = setup(schemas)
    objective(scoped, interval_hours=24, subjects_per_run=2)

    def broken(_: sessionmaker[Session]) -> object:
        raise RuntimeError("shop is down")

    monkeypatch.setattr(worker, "_shopify", broken)
    assert any(line.split()[1] == "run" for line in worker.run_once())
    assert "job failed" in caplog.text
