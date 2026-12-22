"""Named operators, roles, tenants, single sign-on and sign-in limits."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from evals.runner.fake import EchoRuntime
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker
from tests.api.test_api import ROOT
from tests.policy.helpers import NOW
from tests.store.conftest import SchemaFactory

from psa.api import create_app
from psa.api.auth import LOGIN_LIMIT, Operator, Settings, create_operator, hash_password
from psa.clock import SimulatedClock
from psa.store import make_session_factory
from psa.store.platform import (
    AccessLogRow,
    Autonomy,
    OperatorRole,
    OperatorRow,
    OperatorStatus,
    TenantRow,
    TenantStatus,
)

pytestmark = pytest.mark.db
PASSWORD = "correct horse battery"


@pytest.fixture(scope="module")
def engine(schemas: SchemaFactory) -> Engine:
    return schemas.create()


@pytest.fixture
def factory(engine: Engine) -> sessionmaker[Session]:
    return make_session_factory(engine)


@pytest.fixture
def people(factory: sessionmaker[Session]) -> dict[str, str]:
    """One operator per role in the default tenant, and an admin of another tenant."""
    clock = SimulatedClock(NOW)
    with factory.begin() as db:
        for row in db.scalars(select(OperatorRow)):
            db.delete(row)
        db.merge(
            TenantRow(
                tenant_id="other",
                name="Other shop",
                status=TenantStatus.ACTIVE,
                autonomy=Autonomy.OFF,
                policies={},
                settings={},
                created_at=NOW,
            )
        )
        ids = {
            role.value: create_operator(db, clock, role.value, role, password=PASSWORD).operator_id
            for role in OperatorRole
        }
        ids["stranger"] = create_operator(
            db, clock, "stranger", OperatorRole.ADMIN, password=PASSWORD, tenant_id="other"
        ).operator_id
    return ids


def make_client(factory: sessionmaker[Session], tmp_path: Path, **extra: str) -> TestClient:
    settings = Settings(
        _env_file=None,  # pyright: ignore[reportCallIssue]
        demo_passcode=SecretStr("test-passcode"),
        app_auth_secret=SecretStr("s" * 32),
        policies_dir=ROOT / "policies",
        reports_dir=tmp_path,
        **extra,
    )
    clock = SimulatedClock(NOW)
    return TestClient(
        create_app(runtime_factory=EchoRuntime, sessions=factory, clock=clock, settings=settings)
    )


@pytest.fixture
def client(
    factory: sessionmaker[Session], people: dict[str, str], tmp_path: Path
) -> Iterator[TestClient]:
    from psa.store.models import RateLimitRow

    with factory.begin() as db:
        db.query(RateLimitRow).delete()
    with make_client(factory, tmp_path) as client:
        yield client


def sign_in(client: TestClient, username: str) -> dict[str, str]:
    response = client.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["token"]}


def test_each_role_can_do_only_its_part(client: TestClient) -> None:
    expected = {"viewer": 403, "reviewer": 201, "manager": 201, "admin": 201}
    for username, status in expected.items():
        headers = sign_in(client, username)
        assert client.get("/api/auth/me", headers=headers).json()["role"] == username
        assert client.get("/api/conversations", headers=headers).status_code == 200
        started = client.post("/api/conversations", json={}, headers=headers)
        assert started.status_code == status


def test_tenants_cannot_see_each_other(client: TestClient, factory: sessionmaker[Session]) -> None:
    mine = client.post("/api/conversations", json={}, headers=sign_in(client, "admin")).json()
    path = f"/api/conversations/{mine['conversation_id']}"
    stranger = sign_in(client, "stranger")
    assert client.get("/api/conversations", headers=stranger).json()["items"] == []
    assert client.get(f"{path}/events", headers=stranger).status_code == 404
    said = client.post(f"{path}/messages", json={"text": "hi"}, headers=stranger)
    assert said.status_code == 404


def test_wrong_and_unknown_users_look_the_same(client: TestClient) -> None:
    answers = {
        client.post("/api/auth/login", json={"username": u, "password": "wrong-password"}).text
        for u in ("admin", "nobody")
    }
    assert len(answers) == 1


def test_sign_in_attempts_are_limited(client: TestClient) -> None:
    body = {"username": "admin", "password": "wrong-password"}
    codes = [client.post("/api/auth/login", json=body).status_code for _ in range(LOGIN_LIMIT + 1)]
    assert codes == [401] * LOGIN_LIMIT + [429]
    right = client.post("/api/auth/login", json={"username": "admin", "password": PASSWORD})
    assert right.status_code == 429


def test_disabling_and_signing_out_take_effect_at_once(
    client: TestClient, factory: sessionmaker[Session], people: dict[str, str]
) -> None:
    headers = sign_in(client, "manager")
    assert client.post("/api/auth/logout", headers=headers).status_code == 204
    assert client.get("/api/auth/me", headers=headers).status_code == 401
    headers = sign_in(client, "manager")
    with factory.begin() as db:
        row = db.get(OperatorRow, people["manager"])
        assert row is not None
        row.status = OperatorStatus.DISABLED
    assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_demo_sign_in_is_refused_in_production(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    login = client.post("/api/auth/demo-login", json={"passcode": "test-passcode"})
    headers = {"Authorization": "Bearer " + login.json()["token"]}
    assert client.get("/api/auth/me", headers=headers).json()["username"] == "demo-operator"
    monkeypatch.setenv("PSA_PROFILE", "production")
    refused = client.post("/api/auth/demo-login", json={"passcode": "test-passcode"})
    assert refused.status_code == 401
    assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_reading_a_conversation_is_recorded(
    client: TestClient, factory: sessionmaker[Session], people: dict[str, str]
) -> None:
    headers = sign_in(client, "reviewer")
    identifier = client.post("/api/conversations", json={}, headers=headers).json()[
        "conversation_id"
    ]
    client.get(f"/api/conversations/{identifier}/events", headers=headers)
    with factory() as db:
        rows = db.scalars(select(AccessLogRow).where(AccessLogRow.resource == identifier)).all()
    assert [(r.operator_id, r.action) for r in rows] == [
        (people["reviewer"], "conversation.start"),
        (people["reviewer"], "conversation.read"),
    ]


def test_single_sign_on(
    factory: sessionmaker[Session], people: dict[str, str], tmp_path: Path
) -> None:
    key, wrong = (rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in "ab")
    client = make_client(
        factory,
        tmp_path,
        oidc_issuer="https://id.example.com",
        oidc_audience="console",
        oidc_jwks_url="https://id.example.com/keys",
    )
    platform = client.app.state.platform  # type: ignore[attr-defined]
    platform.authenticator._jwks = SimpleNamespace(
        get_signing_key_from_jwt=lambda _token: SimpleNamespace(key=key.public_key())
    )
    with factory.begin() as db:
        row = db.get(OperatorRow, people["reviewer"])
        assert row is not None
        row.external_subject = "https://id.example.com|user-1"

    def status(signer: rsa.RSAPrivateKey = key, **changes: object) -> int:
        now = int(time.time())
        claims = {
            "iss": "https://id.example.com",
            "aud": "console",
            "sub": "user-1",
            "iat": now,
            "exp": now + 60,
            **changes,
        }
        token = jwt.encode(claims, signer, algorithm="RS256")
        return client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code

    assert status() == 200
    assert status(wrong) == 401
    assert status(aud="another-app") == 401
    assert status(iss="https://evil.example.com") == 401
    assert status(sub="unknown") == 401
    assert status(exp=int(time.time()) - 1) == 401
    forged = jwt.encode({"sub": "user-1"}, "x" * 32, algorithm="HS256")
    headers = {"Authorization": f"Bearer {forged}"}
    assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_roles_are_ordered_and_passwords_have_a_minimum() -> None:
    reviewer = Operator("o", "u", OperatorRole.REVIEWER, "t")
    assert [reviewer.has(r) for r in OperatorRole] == [True, True, False, False]
    with pytest.raises(ValueError, match="12"):
        hash_password("too short")
