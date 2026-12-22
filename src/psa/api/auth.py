"""Console sign-in: named operators with roles, session tokens and optional single sign-on.

A bearer token is either one of ours (HMAC, issued after a password or demo login) or an ID
token from the configured OpenID Connect provider. Either way the operator's role, status and
tenant are read from the database on every request, so changes take effect at once.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import jwt
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from psa.clock import Clock
from psa.llm.profiles import Profile, current_profile
from psa.store import new_id
from psa.store.db import DEFAULT_TENANT
from psa.store.platform import (
    OperatorRole,
    OperatorRow,
    OperatorStatus,
    TenantRow,
    TenantStatus,
)
from psa.store.rate_limit import count_hit

LOGIN_LIMIT = 10
LOGIN_WINDOW = timedelta(minutes=15)
DEMO_USERNAME = "demo-operator"
AUDIENCE = "psa-console"
ROLE_ORDER = list(OperatorRole)
DEMO_PROFILES = frozenset({Profile.DEVELOPMENT, Profile.TEST, Profile.DEMO, Profile.EVAL})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    demo_passcode: SecretStr | None = None
    """Shared passcode for the demo operator; refused in the pilot and production profiles."""
    app_auth_secret: SecretStr = Field(min_length=32)
    token_ttl_seconds: int = Field(default=28800, gt=0)
    web_origin: str = "http://localhost:3000"
    policy_set: str = "larkspur-returns"
    policy_version: str = "2026.12.21-1"
    """Used by tenants that haven't chosen a version."""
    policies_dir: Path = Path("policies")
    reports_dir: Path = Path("evals/reports")
    metrics_token: SecretStr = SecretStr("")
    """Bearer token for GET /metrics, which is off without it."""
    oidc_issuer: str = ""
    oidc_audience: str = ""
    oidc_jwks_url: str = ""


class AuthError(ValueError):
    """Safe to show: never says which part of a sign-in was wrong."""


class RateLimitedError(AuthError):
    pass


@dataclass(frozen=True)
class Operator:
    operator_id: str
    username: str
    role: OperatorRole
    tenant_id: str

    def has(self, role: OperatorRole) -> bool:
        return ROLE_ORDER.index(self.role) >= ROLE_ORDER.index(role)


def hash_password(password: str) -> str:
    if len(password) < 12:
        raise ValueError("a password needs at least 12 characters")
    salt = secrets.token_bytes(16)
    return f"scrypt${salt.hex()}${_scrypt(password, salt).hex()}"


def _scrypt(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)


_DUMMY_HASH = f"scrypt${'00' * 16}${'00' * 64}"


def _password_matches(password: str, stored: str | None) -> bool:
    # Unknown users cost the same time as known ones.
    _, salt, digest = (stored or _DUMMY_HASH).split("$")
    return hmac.compare_digest(_scrypt(password, bytes.fromhex(salt)).hex(), digest)


def encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def sign(payload: dict[str, object], secret: str) -> str:
    body = encode(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode())
    signature = hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest()
    return f"{body}.{encode(signature)}"


def issue(secret: str, expires: datetime, operator_id: str, epoch: int = 0) -> str:
    return sign(
        {
            "aud": AUDIENCE,
            "sub": operator_id,
            "epoch": epoch,
            "exp": int(expires.timestamp()),
            "nonce": secrets.token_hex(16),
        },
        secret,
    )


def verify(token: str, secret: str, now: datetime) -> tuple[str, int]:
    """(operator id, token epoch) of a valid session token."""
    try:
        body, signature = token.split(".")
        expected = encode(hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(signature, expected):
            raise ValueError("invalid signature")
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        if payload["aud"] != AUDIENCE:
            raise ValueError("invalid audience")
        if not isinstance(payload["exp"], int) or payload["exp"] <= now.timestamp():
            raise ValueError("expired token")
        return str(payload["sub"]), int(payload["epoch"])
    except (ValueError, KeyError, TypeError, UnicodeError) as error:
        raise AuthError("Invalid or expired bearer token") from error


def create_operator(
    db: Session,
    clock: Clock,
    username: str,
    role: OperatorRole,
    *,
    password: str | None = None,
    external_subject: str | None = None,
    tenant_id: str | None = None,
) -> OperatorRow:
    row = OperatorRow(
        operator_id=new_id("opr"),
        username=username.strip().casefold(),
        role=role,
        status=OperatorStatus.ACTIVE,
        password_hash=hash_password(password) if password else None,
        external_subject=external_subject,
        created_at=clock.now(),
    )
    if tenant_id is not None:
        row.tenant_id = tenant_id
    db.add(row)
    db.flush()
    return row


@dataclass
class Authenticator:
    """Uses unscoped sessions: the tenant isn't known until the operator is."""

    sessions: sessionmaker[Session]
    clock: Clock
    settings: Settings

    def __post_init__(self) -> None:
        oidc = (
            self.settings.oidc_issuer,
            self.settings.oidc_audience,
            self.settings.oidc_jwks_url,
        )
        if any(oidc) and not all(oidc):
            raise ValueError("OIDC_ISSUER, OIDC_AUDIENCE and OIDC_JWKS_URL must be set together")
        self._jwks = jwt.PyJWKClient(self.settings.oidc_jwks_url) if all(oidc) else None

    # ------------------------------------------------------------------ sign in

    def login(self, username: str, password: str, *, client: str) -> tuple[str, datetime]:
        username = username.strip().casefold()
        self._limit("user", username)
        self._limit("client", client)
        with self.sessions() as db:
            row = db.scalars(
                select(OperatorRow).where(OperatorRow.username == username)
            ).one_or_none()
        matches = _password_matches(password, row.password_hash if row else None)
        if row is None or not matches or row.status is not OperatorStatus.ACTIVE:
            raise AuthError("Invalid username or password")
        return self._issue(row)

    def demo_login(self, passcode: str, *, client: str) -> tuple[str, datetime]:
        expected = self.settings.demo_passcode
        if expected is None or current_profile() not in DEMO_PROFILES:
            raise AuthError("Demo sign-in is off")
        self._limit("client", client)
        if not hmac.compare_digest(passcode.encode(), expected.get_secret_value().encode()):
            raise AuthError("Invalid demo passcode")
        with self.sessions.begin() as db:
            row = db.scalars(
                select(OperatorRow).where(OperatorRow.username == DEMO_USERNAME)
            ).one_or_none() or create_operator(
                db, self.clock, DEMO_USERNAME, OperatorRole.ADMIN, tenant_id=DEFAULT_TENANT
            )
        return self._issue(row)

    def sign_out(self, operator: Operator) -> None:
        """End every session of this operator."""
        with self.sessions.begin() as db:
            row = db.get(OperatorRow, operator.operator_id, with_for_update=True)
            assert row is not None
            row.token_epoch += 1

    # ------------------------------------------------------------------ each request

    def authenticate(self, token: str) -> Operator:
        if token.count(".") == 2:
            query = select(OperatorRow).where(OperatorRow.external_subject == self._subject(token))
            epoch = None
        else:
            secret = self.settings.app_auth_secret.get_secret_value()
            operator_id, epoch = verify(token, secret, self.clock.now())
            query = select(OperatorRow).where(OperatorRow.operator_id == operator_id)
        with self.sessions() as db:
            row = db.scalars(query).one_or_none()
            tenant = db.get(TenantRow, row.tenant_id) if row else None
        if (
            row is None
            or row.status is not OperatorStatus.ACTIVE
            or (epoch is not None and epoch != row.token_epoch)
            or (row.username == DEMO_USERNAME and current_profile() not in DEMO_PROFILES)
            or tenant is None
            or tenant.status is not TenantStatus.ACTIVE
        ):
            raise AuthError("Invalid or expired bearer token")
        return Operator(row.operator_id, row.username, row.role, row.tenant_id)

    # ------------------------------------------------------------------ helpers

    def _issue(self, row: OperatorRow) -> tuple[str, datetime]:
        expires = self.clock.now() + timedelta(seconds=self.settings.token_ttl_seconds)
        secret = self.settings.app_auth_secret.get_secret_value()
        return issue(secret, expires, row.operator_id, row.token_epoch), expires

    def _limit(self, kind: str, value: str) -> None:
        with self.sessions.begin() as db:
            count = count_hit(db, "login", kind, value, now=self.clock.now(), window=LOGIN_WINDOW)
        if count > (LOGIN_LIMIT if kind == "user" else LOGIN_LIMIT * 5):
            raise RateLimitedError("Too many sign-in attempts; try again later")

    def _subject(self, token: str) -> str:
        if self._jwks is None:
            raise AuthError("Invalid or expired bearer token")
        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                self._jwks.get_signing_key_from_jwt(token).key,
                algorithms=["RS256", "ES256"],
                audience=self.settings.oidc_audience,
                issuer=self.settings.oidc_issuer,
                options={"require": ["exp", "iat", "sub"]},
            )
        except jwt.PyJWTError as error:
            raise AuthError("Invalid or expired bearer token") from error
        return f"{claims['iss']}|{claims['sub']}"
