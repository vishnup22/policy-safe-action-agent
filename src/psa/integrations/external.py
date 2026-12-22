"""Everything outside the database that actions can reach, built once from configuration."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from psa.clock import Clock
from psa.integrations.shopify.client import ShopifyClients, ShopifyConfigError
from psa.integrations.shopify.gateway import ShopifyWrites
from psa.integrations.shopify.mapping import UnsupportedRecordError
from psa.integrations.shopify.sync import ShopifySync, TryLaterError
from psa.store import new_id
from psa.store.platform import ConnectionMode, ConnectionRow, ExternalRecordRow
from psa.tools import PaymentsGateway, gateway_from_env
from psa.tools.errors import ToolFailure
from psa.tools.messages import MessageGateway, messages_from_env

logger = logging.getLogger(__name__)
REFRESH_ERRORS = (
    ToolFailure,
    TryLaterError,
    UnsupportedRecordError,
    ShopifyConfigError,
    OperationalError,
)


@dataclass
class External:
    payments: PaymentsGateway = field(default_factory=gateway_from_env)
    messages: MessageGateway = field(default_factory=messages_from_env)
    shopify: ShopifyClients = field(default_factory=ShopifyClients.from_env)

    def __post_init__(self) -> None:
        self._writes = ShopifyWrites(self.shopify, self.payments)

    def gateways(self) -> dict[str, Any]:
        return {"payments": self._writes, "orders": self._writes, "messages": self.messages}

    def refresh(self, sessions: sessionmaker[Session], clock: Clock, resource: str | None) -> None:
        """Read a connected record again before a decision about it.

        Failures are only logged: the record then stays stale, and `check_connection` refuses
        the action.
        """
        if resource is None or not self.shopify.credentials:
            return
        kind, _, ours = resource.partition(":")
        with sessions() as db:
            found = db.execute(
                select(ExternalRecordRow.external_id, ConnectionRow)
                .join(ConnectionRow)
                .where(ExternalRecordRow.kind == kind, ExternalRecordRow.internal_id == ours)
            ).first()
        if found is None:
            return
        gid, connection = found
        try:
            sync = self.sync(sessions, clock, connection)
            if kind == "order":
                sync.order(gid)
            elif kind == "customer":
                sync.customer(gid)
        except REFRESH_ERRORS as exc:
            logger.warning("could not refresh %s: %s", resource, exc)

    def sync(
        self, sessions: sessionmaker[Session], clock: Clock, connection: ConnectionRow
    ) -> ShopifySync:
        client = self.shopify.get(connection.account)
        return ShopifySync(sessions, clock, client, connection.connection_id)


def connect(
    db: Session,
    clock: Clock,
    account: str,
    *,
    mode: ConnectionMode = ConnectionMode.READ_ONLY,
    credentials: Mapping[str, Any],
) -> ConnectionRow:
    """Register a store for the current tenant. Starts read-only unless told otherwise."""
    account = account.strip().lower()
    if account not in credentials:
        raise ShopifyConfigError(f"no credentials are configured for {account}")
    row = ConnectionRow(
        connection_id=new_id("con"),
        provider="shopify",
        account=account,
        mode=mode,
        sync_state={},
        created_at=clock.now(),
    )
    db.add(row)
    db.flush()
    return row
