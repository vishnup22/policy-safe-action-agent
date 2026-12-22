"""What every console route shares: the signed-in operator, their tenant's data and runtime."""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, field
from threading import RLock
from typing import Annotated, Any

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session, sessionmaker

from psa.api.auth import Authenticator, AuthError, Operator, Settings
from psa.autonomy import AutonomousRunner
from psa.clock import Clock
from psa.domain import SystemUnderTest
from psa.executor import ActionService, Executor, SharedCircuitBreaker
from psa.integrations.external import External
from psa.llm import client_from_env
from psa.policy import PolicyRegistry
from psa.runtime.ports import AgentRuntime, RuntimeConfig, RuntimeFactory
from psa.store import tenant_sessions
from psa.store.db import DEFAULT_TENANT
from psa.store.platform import AccessLogRow, OperatorRole, TenantRow


@dataclass
class Platform:
    runtime_factory: RuntimeFactory
    sessions: sessionmaker[Session]
    clock: Clock
    settings: Settings
    registry: PolicyRegistry
    external: External = field(default_factory=External)
    _runtimes: dict[str, AgentRuntime] = field(default_factory=dict[str, AgentRuntime])
    _scoped: dict[str, sessionmaker[Session]] = field(
        default_factory=dict[str, sessionmaker[Session]]
    )
    _lock: Any = field(default_factory=RLock)

    def __post_init__(self) -> None:
        self.authenticator = Authenticator(self.sessions, self.clock, self.settings)
        # Built at startup so a wrong model or payment setting stops the process here.
        self._runtimes[DEFAULT_TENANT] = self._build(DEFAULT_TENANT, self.settings.policy_version)

    def scoped(self, tenant_id: str) -> sessionmaker[Session]:
        with self._lock:
            if tenant_id not in self._scoped:
                self._scoped[tenant_id] = tenant_sessions(self.sessions, tenant_id)
            return self._scoped[tenant_id]

    def policy_version(self, tenant_id: str, policy_set: str | None = None) -> str:
        policy_set = policy_set or self.settings.policy_set
        with self.scoped(tenant_id)() as db:
            row = db.get(TenantRow, tenant_id)
        chosen = row.policies.get(policy_set) if row else None
        if chosen is not None:
            return chosen
        if policy_set == self.settings.policy_set:
            return self.settings.policy_version
        return self.registry.latest(policy_set).version

    def _build(self, tenant_id: str, version: str) -> AgentRuntime:
        config = RuntimeConfig(
            system=SystemUnderTest.GUARDED,
            policy_set=self.settings.policy_set,
            policy_version=version,
        )
        return self.runtime_factory(config, sessions=self.scoped(tenant_id), clock=self.clock)

    def runner(self, tenant_id: str) -> AutonomousRunner:
        sessions = self.scoped(tenant_id)
        executor = Executor(
            self.clock,
            gateways=self.external.gateways(),
            breaker=SharedCircuitBreaker(sessions, self.clock),
        )
        service = ActionService(executor, refresh=self.external.refresh)
        llm = client_from_env("LLM") if os.environ.get("LLM_MODEL", "").strip() else None
        return AutonomousRunner(sessions, self.clock, service, self.registry, llm)

    def runtime(self, tenant_id: str) -> AgentRuntime:
        version = self.policy_version(tenant_id)
        with self._lock:
            runtime = self._runtimes.get(tenant_id)
            if runtime is None:
                runtime = self._runtimes[tenant_id] = self._build(tenant_id, version)
            elif runtime.config.policy_version != version:
                runtime.set_policy_version(version)
            return runtime


@dataclass(frozen=True)
class Console:
    """One request by one operator. `sessions` can only reach their tenant."""

    platform: Platform
    operator: Operator

    @property
    def sessions(self) -> sessionmaker[Session]:
        return self.platform.scoped(self.operator.tenant_id)

    @property
    def runtime(self) -> AgentRuntime:
        return self.platform.runtime(self.operator.tenant_id)

    @property
    def clock(self) -> Clock:
        return self.platform.clock

    def record(self, action: str, resource: str, db: Session | None = None) -> None:
        """Who looked at or changed what. Pass `db` to commit it with the change itself."""
        row = AccessLogRow(
            operator_id=self.operator.operator_id,
            action=action,
            resource=resource[:200],
            at=self.clock.now(),
        )
        if db is not None:
            db.add(row)
            return
        with self.sessions.begin() as own:
            own.add(row)


def console(role: OperatorRole) -> Callable[..., Console]:
    """A dependency that admits operators with at least `role`."""

    def dependency(
        request: Request, authorization: Annotated[str | None, Header()] = None
    ) -> Console:
        platform: Platform = request.app.state.platform
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(401, "Bearer token required")
        try:
            operator = platform.authenticator.authenticate(authorization[7:])
        except AuthError as error:
            raise HTTPException(401, str(error)) from error
        if not operator.has(role):
            raise HTTPException(403, f"This needs the {role.value} role")
        return Console(platform, operator)

    return dependency


Viewer = Annotated[Console, Depends(console(OperatorRole.VIEWER))]
Reviewer = Annotated[Console, Depends(console(OperatorRole.REVIEWER))]
Manager = Annotated[Console, Depends(console(OperatorRole.MANAGER))]
Admin = Annotated[Console, Depends(console(OperatorRole.ADMIN))]
