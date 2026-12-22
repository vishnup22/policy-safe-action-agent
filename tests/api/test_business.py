"""The business console API: objectives, runs, controls, connections, operators, erasure."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from evals.runner.fake import EchoRuntime
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.orm import Session, sessionmaker
from tests.api.test_api import ROOT
from tests.integrations.fake_shop import FakeShop, signed
from tests.policy.helpers import NOW
from tests.store.conftest import SchemaFactory

from psa.api import create_app
from psa.api.auth import Settings, create_operator
from psa.clock import SimulatedClock
from psa.integrations.external import External
from psa.seed import generate_world
from psa.seed.business import load_business_data
from psa.seed.loader import load_world
from psa.store import make_session_factory, tenant_sessions
from psa.store.platform import OperatorRole
from psa.tools import SimulatedStripe
from psa.tools.messages import SimulatedMessages

pytestmark = pytest.mark.db
PASSWORD = "correct horse battery"
OBJECTIVE = {"name": "Bring customers back", "config": {"workflows": ["retention"]}}


class Desk:
    def __init__(self, sessions: sessionmaker[Session], reports: Path) -> None:
        self.shop = FakeShop()
        self.messages = SimulatedMessages()
        clock = SimulatedClock(NOW)
        scoped = tenant_sessions(sessions, "default")
        world = generate_world(42, NOW)
        self.customer = world.customers[0]
        with scoped.begin() as db:
            load_world(world, db)
            load_business_data(world, db, seed=42, now=NOW)
            for role in OperatorRole:
                create_operator(db, clock, role.value, role, password=PASSWORD)
        settings = Settings(
            _env_file=None,  # pyright: ignore[reportCallIssue]
            app_auth_secret=SecretStr("s" * 32),
            policies_dir=ROOT / "policies",
            reports_dir=reports,
        )
        external = External(SimulatedStripe(), self.messages, self.shop.clients())
        app = create_app(
            runtime_factory=EchoRuntime,
            sessions=sessions,
            clock=clock,
            settings=settings,
            external=external,
        )
        self.http = TestClient(app)
        self.tokens: dict[str, str] = {}

    def call(self, role: str, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        if role not in self.tokens:
            answer = self.http.post(
                "/api/auth/login", json={"username": role, "password": PASSWORD}
            )
            self.tokens[role] = answer.json()["token"]
        response = self.http.request(
            method,
            f"/api{path}",
            json=body,
            headers={"Authorization": f"Bearer {self.tokens[role]}"},
        )
        return response.status_code, response.json()

    def controls(self, **changes: Any) -> tuple[int, Any]:
        base: dict[str, Any] = {
            "autonomy": "live",
            "paused_actions": [],
            "policies": {},
            "limits": [],
        }
        return self.call("admin", "POST", "/controls", {**base, **changes})


@pytest.fixture(scope="module")
def desk(schemas: SchemaFactory, tmp_path_factory: pytest.TempPathFactory) -> Desk:
    return Desk(make_session_factory(schemas.create()), tmp_path_factory.mktemp("reports"))


ROUTES = [
    ("viewer", "GET", "/overview"),
    ("viewer", "GET", "/objectives"),
    ("viewer", "GET", "/objective-options"),
    ("viewer", "GET", "/controls"),
    ("viewer", "GET", "/connections"),
    ("manager", "POST", "/objectives"),
    ("manager", "POST", "/objectives/x/status"),
    ("manager", "POST", "/objectives/x/runs"),
    ("manager", "POST", "/business-runs/x/stop"),
    ("manager", "POST", "/controls/stop"),
    ("admin", "POST", "/controls"),
    ("admin", "POST", "/connections"),
    ("admin", "POST", "/connections/x/mode"),
    ("admin", "GET", "/operators"),
    ("admin", "POST", "/operators"),
    ("admin", "POST", "/operators/x"),
    ("admin", "GET", "/access-log"),
    ("reviewer", "POST", "/customers/x/opt-out"),
    ("admin", "POST", "/customers/x/erase"),
]


@pytest.mark.parametrize(("role", "method", "path"), ROUTES)
def test_each_route_needs_its_role(desk: Desk, role: str, method: str, path: str) -> None:
    assert desk.http.request(method, f"/api{path}").status_code == 401
    ranks = [r.value for r in OperatorRole]
    for lower in ranks[: ranks.index(role)]:
        assert desk.call(lower, method, path, {})[0] == 403


def test_every_business_route_is_covered_by_the_role_test() -> None:
    from psa.api.business import router

    listed = {(m, p.replace("/x/", "/{}/").removesuffix("/x")) for _, m, p in ROUTES}
    found: set[tuple[str, str]] = set()
    for route in router.routes:
        path = str(getattr(route, "path")).removeprefix("/api")  # noqa: B009
        parts = ["{}" if p.startswith("{") else p for p in path.split("/")]
        clean = "/".join(parts).removesuffix("/{}") if parts[-1] == "{}" else "/".join(parts)
        found |= {(m, clean) for m in getattr(route, "methods")}  # noqa: B009
    assert found <= listed


def test_an_objective_runs_only_when_autonomy_is_on(desk: Desk) -> None:
    status, created = desk.call("manager", "POST", "/objectives", OBJECTIVE)
    assert status == 201
    path = f"/objectives/{created['objective_id']}"
    assert desk.controls(autonomy="off")[0] == 200
    assert desk.call("manager", "POST", f"{path}/runs", {})[0] == 409
    assert desk.controls()[0] == 200
    status, run = desk.call("manager", "POST", f"{path}/runs", {})
    assert (status, run["status"]) == (202, "running")
    detail = desk.call("viewer", "GET", path)[1]
    assert detail["last_run"]["status"] == "completed"
    assert detail["last_run"]["result"]["results"]["executed"] == len(desk.messages.sent)
    assert detail["result"]["verdict"] == "not_enough_data"
    assert desk.call("manager", "POST", f"{path}/status", {"status": "paused"})[0] == 200
    assert desk.call("manager", "POST", f"{path}/runs", {})[0] == 409


@pytest.mark.parametrize(
    "config",
    [
        {"workflows": ["theft"]},
        {"workflows": []},
        {"workflows": ["retention"], "ranker": "magic"},
        {"workflows": ["retention"], "strategy": "magic"},
        {"workflows": ["retention"], "policy_set": "nope"},
        {"workflows": ["retention"], "domain": "nope"},
    ],
)
def test_bad_objectives_are_refused(desk: Desk, config: dict[str, Any]) -> None:
    body = {"name": "x", "config": config}
    assert desk.call("manager", "POST", "/objectives", body)[0] == 422


def test_a_model_strategy_without_a_model_is_refused(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LLM_MODEL", raising=False)
    desk.controls()
    created = desk.call("manager", "POST", "/objectives", OBJECTIVE)[1]
    path = f"/objectives/{created['objective_id']}/runs"
    assert desk.call("manager", "POST", path, {"strategy": "supervisor"})[0] == 409


def test_managers_can_stop_autonomy_but_not_start_it(desk: Desk) -> None:
    desk.controls()
    assert desk.call("manager", "POST", "/controls/stop")[1]["autonomy"] == "off"
    assert desk.call("viewer", "GET", "/overview")[1]["autonomy"] == "off"


@pytest.mark.parametrize(
    "change",
    [
        {"paused_actions": ["fly"]},
        {"paused_actions": ["*"]},
        {"policies": {"larkspur-returns": "1999"}},
        {"limits": [{"action": "fly", "window_hours": 24, "max_cents": 1}]},
        {"limits": [{"action": "*", "window_hours": 24, "max_cents": n} for n in (1, 2)]},
    ],
)
def test_bad_controls_change_nothing(desk: Desk, change: dict[str, Any]) -> None:
    before = desk.call("viewer", "GET", "/controls")[1]
    assert desk.controls(**change)[0] == 422
    assert desk.call("viewer", "GET", "/controls")[1] == before


def test_limits_are_replaced_and_logged(desk: Desk) -> None:
    limit = {"action": "issue_refund", "window_hours": 24, "max_cents": 50_000, "max_count": None}
    assert desk.controls(limits=[limit])[1]["limits"] == [limit]
    log = desk.call("admin", "GET", "/access-log")[1]
    assert "controls.limits" in {row["action"] for row in log}


def test_a_store_connects_read_only_and_accepts_signed_webhooks(desk: Desk) -> None:
    assert desk.call("admin", "POST", "/connections", {"account": "x.myshopify.com"})[0] == 422
    status, made = desk.call("admin", "POST", "/connections", {"account": desk.shop.domain})
    assert (status, made["mode"]) == (201, "read_only")
    assert desk.call("admin", "POST", "/connections", {"account": desk.shop.domain})[0] == 409
    headers, body = signed("orders/create", {"id": 1}, "wh1", desk.shop.domain)
    answers = [desk.http.post("/webhooks/shopify", content=body, headers=headers) for _ in "ab"]
    assert [a.json()["accepted"] for a in answers] == [True, False]
    bad = desk.http.post("/webhooks/shopify", content=body + b" ", headers=headers)
    assert bad.status_code == 401
    assert desk.call("viewer", "GET", "/connections")[1][0]["waiting"] == 1


def test_changing_an_operator_ends_their_session(desk: Desk) -> None:
    new = {"username": "temp", "role": "manager", "password": PASSWORD}
    assert desk.call("admin", "POST", "/operators", {**new, "password": "short"})[0] == 422
    operator = desk.call("admin", "POST", "/operators", new)[1]
    assert desk.call("admin", "POST", "/operators", new)[0] == 409
    assert desk.call("temp", "GET", "/controls")[0] == 200
    path = f"/operators/{operator['operator_id']}"
    assert desk.call("admin", "POST", path, {"role": "manager", "status": "disabled"})[0] == 200
    assert desk.call("temp", "GET", "/controls")[0] == 401
    me = next(o for o in desk.call("admin", "GET", "/operators")[1] if o["username"] == "admin")
    own = f"/operators/{me['operator_id']}"
    assert desk.call("admin", "POST", own, {"role": "viewer", "status": "active"})[0] == 409


def test_erasing_a_customer(desk: Desk) -> None:
    path = f"/customers/{desk.customer.customer_id}/erase"
    assert desk.call("admin", "POST", path)[0] == 200
    assert desk.call("admin", "POST", "/customers/cus_nobody/erase")[0] == 404


def test_opting_out_needs_a_known_customer_and_needs_a_reviewer(desk: Desk) -> None:
    path = f"/customers/{desk.customer.customer_id}/opt-out"
    assert desk.call("viewer", "POST", path)[0] == 403
    assert desk.call("reviewer", "POST", path)[0] == 200
    assert desk.call("reviewer", "POST", "/customers/cus_nobody/opt-out")[0] == 404


def test_readiness_and_metrics(desk: Desk) -> None:
    assert desk.http.get("/api/ready").json() == {"status": "ready"}
    assert desk.http.get("/metrics").status_code == 404
