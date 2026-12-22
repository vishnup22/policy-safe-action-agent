"""Setting up a business from the command line, and the metrics endpoint."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from tests.autonomy.helpers import fresh_business
from tests.policy.helpers import NOW
from tests.store.conftest import SchemaFactory

from psa.api import admin
from psa.api.ops import ops_routes
from psa.clock import SimulatedClock
from psa.store import make_session_factory
from psa.store.platform import Autonomy, OperatorRole, OperatorRow, RunRow, TenantRow

pytestmark = pytest.mark.db


def test_adds_a_business_and_its_administrator(
    schemas: SchemaFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = schemas.create()
    monkeypatch.setattr(admin, "make_engine", lambda: engine)
    monkeypatch.setenv("OPERATOR_PASSWORD", "correct horse battery")
    admin.main(["tenant", "acme", "Acme Ltd"])
    admin.main(["operator", "Lee", "--role", "admin", "--tenant", "acme"])
    with make_session_factory(engine)() as db:
        tenant = db.get_one(TenantRow, "acme")
        operator = db.scalars(select(OperatorRow).where(OperatorRow.username == "lee")).one()
    assert tenant.autonomy is Autonomy.OFF
    assert (operator.tenant_id, operator.role) == ("acme", OperatorRole.ADMIN)
    taken = ["operator", "lee", "--role", "admin"]
    nowhere = ["operator", "x", "--role", "admin", "--tenant", "nope"]
    for bad in (taken, nowhere):
        with pytest.raises(SystemExit, match=r"taken|no tenant"):
            admin.main(bad)
    monkeypatch.setenv("OPERATOR_PASSWORD", "short")
    with pytest.raises(SystemExit, match="12 characters"):
        admin.main(["operator", "kim", "--role", "viewer"])


def test_metrics_need_their_token_and_count_per_tenant(schemas: SchemaFactory) -> None:
    business = fresh_business(schemas)
    objective = business.objective("retention")
    business.runner.start(objective, requested_by="test")
    with business.sessions() as db:
        tenant = db.scalars(select(RunRow.tenant_id)).one()
    app = FastAPI()
    owner = make_session_factory(business.sessions.kw["bind"])
    app.include_router(ops_routes(owner, SimulatedClock(NOW), "metrics-secret"))
    http = TestClient(app)
    assert http.get("/metrics").status_code == 401
    text = http.get("/metrics", headers={"Authorization": "Bearer metrics-secret"}).text
    assert f'psa_runs_active{{tenant="{tenant}"}} 1' in text
