"""One pass over everything that is due, tenant by tenant."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from psa.autonomy import AutonomousRunner, ObjectiveBusyError
from psa.clock import Clock, SystemClock
from psa.decisioning.outcomes import attribute_orders, expire_offers
from psa.executor import ActionService, Executor, Reconciler, SharedCircuitBreaker
from psa.integrations.external import External
from psa.integrations.shopify.client import ShopifyConfigError
from psa.integrations.shopify.webhooks import WebhookProcessor
from psa.llm import LLMClient, client_from_env
from psa.policy import PolicyRegistry
from psa.privacy import forget_old_conversations
from psa.runtime.factory import default_registry
from psa.scheduler import Scheduler
from psa.store import make_engine, make_session_factory, tenant_sessions
from psa.store.platform import ConnectionRow, TenantRow, TenantStatus
from psa.store.vault import vault_from_env

logger = logging.getLogger(__name__)
Job = Callable[[sessionmaker[Session]], Iterator[str]]
SYNC_EVERY = timedelta(hours=1)


@dataclass
class Worker:
    sessions: sessionmaker[Session]
    clock: Clock
    registry: PolicyRegistry
    external: External = field(default_factory=External)
    llm: LLMClient | None = None
    """Needed only for scheduled objectives that use a model-based strategy."""
    retention_days: int | None = None

    @classmethod
    def from_env(cls) -> Worker:
        days = os.environ.get("PSA_RETENTION_DAYS", "").strip()
        return cls(
            make_session_factory(make_engine(), vault_from_env()),
            SystemClock(),
            default_registry(),
            llm=client_from_env("LLM") if os.environ.get("LLM_MODEL", "").strip() else None,
            retention_days=int(days) if days else None,
        )

    def jobs(self) -> list[Job]:
        return [
            self._follow_ups,
            self._reconcile,
            self._shopify,
            self._outcomes,
            self._objectives,
            self._retention,
        ]

    def run_once(self) -> Iterator[str]:
        with self.sessions() as db:
            tenants = db.scalars(
                select(TenantRow.tenant_id)
                .where(TenantRow.status == TenantStatus.ACTIVE)
                .order_by(TenantRow.tenant_id)
            ).all()
        for tenant_id in tenants:
            scoped = tenant_sessions(self.sessions, tenant_id)
            for job in self.jobs():
                try:
                    for line in job(scoped):
                        yield f"tenant={tenant_id} {line}"
                except Exception:
                    # One tenant's or one job's failure must not stop the others.
                    logger.exception("job failed for tenant %s", tenant_id)

    def _executor(self, sessions: sessionmaker[Session]) -> Executor:
        return Executor(
            self.clock,
            gateways=self.external.gateways(),
            breaker=SharedCircuitBreaker(sessions, self.clock),
        )

    def _follow_ups(self, sessions: sessionmaker[Session]) -> Iterator[str]:
        for item in Scheduler(sessions, self.clock).run_due():
            yield f"fired {item.follow_up_id} conversation={item.conversation_id}"

    def _reconcile(self, sessions: sessionmaker[Session]) -> Iterator[str]:
        executor = self._executor(sessions)
        for done in Reconciler(sessions, self.clock, executor, self.registry).run_due():
            yield f"reconciled {done.key} {done.status.value}"

    def _shopify(self, sessions: sessionmaker[Session]) -> Iterator[str]:
        with sessions() as db:
            connections = db.scalars(
                select(ConnectionRow).order_by(ConnectionRow.connection_id)
            ).all()
        for connection in connections:
            try:
                sync = self.external.sync(sessions, self.clock, connection)
            except ShopifyConfigError as exc:
                logger.warning("%s", exc)
                continue
            for delivery, status in WebhookProcessor(sessions, self.clock, sync).run_due():
                yield f"webhook {delivery} {status.value}"
            due = connection.synced_at is None or (
                connection.synced_at <= self.clock.now() - SYNC_EVERY
            )
            if due or "orders_cursor" in connection.sync_state:
                yield f"synced {connection.connection_id} orders={sync.orders(max_pages=5)}"
            if due:
                yield f"synced {connection.connection_id} products={sync.products()}"

    def _outcomes(self, sessions: sessionmaker[Session]) -> Iterator[str]:
        with sessions.begin() as db:
            # Until messages are really delivered, nothing measured here is a business result.
            simulated = self.external.messages.name.endswith("sim")
            closed = attribute_orders(db, self.clock, simulated=simulated)
            expired = expire_offers(db, self.clock)
        if closed or expired:
            yield f"outcomes closed={closed} offers_expired={expired}"

    def _objectives(self, sessions: sessionmaker[Session]) -> Iterator[str]:
        service = ActionService(self._executor(sessions), refresh=self.external.refresh)
        runner = AutonomousRunner(sessions, self.clock, service, self.registry, self.llm)
        for run_id in runner.close_abandoned():
            yield f"run {run_id} abandoned"
        for objective_id in runner.due():
            try:
                report = runner.run(objective_id, requested_by="schedule")
            except ObjectiveBusyError as exc:
                yield f"objective {objective_id} skipped: {exc}"
                continue
            yield f"run {report.run_id} {report.status.value} {report.results}"

    def _retention(self, sessions: sessionmaker[Session]) -> Iterator[str]:
        if self.retention_days is None:
            return
        with sessions.begin() as db:
            count = forget_old_conversations(db, self.clock, days=self.retention_days)
        if count:
            yield f"forgot {count} old conversations"
