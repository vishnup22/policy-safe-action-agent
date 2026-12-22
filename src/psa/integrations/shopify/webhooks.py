"""Signed webhooks: verify, store once, answer fast, and process later from a fresh read."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from psa.clock import Clock
from psa.integrations.shopify.client import Credentials
from psa.integrations.shopify.mapping import UnsupportedRecordError
from psa.integrations.shopify.sync import ShopifySync, TryLaterError
from psa.store import new_id
from psa.store.platform import (
    ConnectionMode,
    ConnectionRow,
    DeliveryStatus,
    ExternalRecordRow,
    WebhookDeliveryRow,
)
from psa.tools.errors import ToolFailure

PROVIDER = "shopify"
MAX_ATTEMPTS = 8
LEASE = timedelta(minutes=2)
ORDER_TOPICS = frozenset(
    {
        "orders/create", "orders/updated", "orders/paid", "orders/cancelled", "orders/fulfilled",
        "orders/partially_fulfilled", "refunds/create", "fulfillments/create",
        "fulfillments/update",
    }
)  # fmt: skip
CUSTOMER_TOPICS = frozenset({"customers/create", "customers/update"})
ERASE_TOPIC = "customers/redact"
UNINSTALLED = "app/uninstalled"
HANDLED = ORDER_TOPICS | CUSTOMER_TOPICS | {ERASE_TOPIC, UNINSTALLED}


class BadSignatureError(PermissionError):
    pass


def verify(body: bytes, signature: str, secret: str) -> bool:
    try:
        given = base64.b64decode(signature, validate=True)
    except (binascii.Error, ValueError):
        return False
    return hmac.compare_digest(given, hmac.digest(secret.encode(), body, hashlib.sha256))


def receive(
    admin: sessionmaker[Session],
    clock: Clock,
    credentials: Mapping[str, Credentials],
    headers: Mapping[str, str],
    body: bytes,
) -> bool:
    """Store a delivery. False if it was seen before.

    Unknown shops and bad signatures raise the same error, so neither can be probed. Only ids
    are kept: the contents are fetched again when the delivery is processed.
    """
    shop = headers.get("x-shopify-shop-domain", "").lower()
    known = credentials.get(shop)
    signature = headers.get("x-shopify-hmac-sha256", "")
    # Check against something even for unknown shops, so timing doesn't reveal them.
    valid = verify(body, signature, known.webhook_secret if known else "unknown")
    topic = headers.get("x-shopify-topic", "")[:64]
    external_id = headers.get("x-shopify-webhook-id", "")[:128]
    if known is None or not valid or not external_id:
        raise BadSignatureError
    now = clock.now()
    with admin.begin() as db:
        connection = db.scalars(
            select(ConnectionRow).where(
                ConnectionRow.provider == PROVIDER, ConnectionRow.account == shop
            )
        ).one_or_none()
        if connection is None:
            raise BadSignatureError
        handled = topic in HANDLED
        stored = db.execute(
            insert(WebhookDeliveryRow)
            .values(
                tenant_id=connection.tenant_id,
                delivery_id=new_id("whk"),
                connection_id=connection.connection_id,
                external_id=external_id,
                topic=topic,
                resource_id=_resource(topic, body),
                status=DeliveryStatus.RECEIVED if handled else DeliveryStatus.IGNORED,
                attempts=0,
                received_at=now,
                next_attempt_at=now if handled else None,
            )
            .on_conflict_do_nothing(constraint="uq_webhook_deliveries_external")
            .returning(WebhookDeliveryRow.delivery_id)
        ).scalar_one_or_none()
    return stored is not None


def _resource(topic: str, body: bytes) -> str | None:
    try:
        data: Any = json.loads(body)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    if topic.startswith(("refunds/", "fulfillments/")):
        kind, value = "Order", data.get("order_id")  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]
    elif topic == ERASE_TOPIC:
        customer: Any = data.get("customer")  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]
        kind, value = "Customer", customer.get("id") if isinstance(customer, dict) else None  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]
    else:
        kind = "Customer" if topic.startswith("customers/") else "Order"
        value = data.get("id")  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]
    return f"gid://shopify/{kind}/{value}" if isinstance(value, int) else None


@dataclass
class WebhookProcessor:
    sessions: sessionmaker[Session]
    clock: Clock
    sync: ShopifySync

    def run_due(self, *, limit: int = 50) -> list[tuple[str, DeliveryStatus]]:
        now = self.clock.now()
        with self.sessions.begin() as db:
            due = db.scalars(
                select(WebhookDeliveryRow)
                .where(
                    WebhookDeliveryRow.connection_id == self.sync.connection_id,
                    WebhookDeliveryRow.status == DeliveryStatus.RECEIVED,
                    WebhookDeliveryRow.next_attempt_at <= now,
                )
                .order_by(WebhookDeliveryRow.received_at, WebhookDeliveryRow.delivery_id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            ).all()
            for row in due:
                row.attempts += 1
                row.next_attempt_at = now + LEASE * 2 ** min(row.attempts - 1, 6)
            work = [(r.delivery_id, r.topic, r.resource_id, r.attempts) for r in due]
        return [(d, self._process(d, topic, gid, attempts)) for d, topic, gid, attempts in work]

    def _process(
        self, delivery_id: str, topic: str, resource: str | None, attempts: int
    ) -> DeliveryStatus:
        error: str | None = None
        try:
            self._apply(topic, resource)
            status = DeliveryStatus.PROCESSED
        except UnsupportedRecordError as exc:
            status, error = DeliveryStatus.IGNORED, str(exc)
        except (TryLaterError, ToolFailure) as exc:
            status = DeliveryStatus.FAILED if attempts >= MAX_ATTEMPTS else DeliveryStatus.RECEIVED
            error = str(exc)
        with self.sessions.begin() as db:
            row = db.get_one(WebhookDeliveryRow, delivery_id)
            row.status, row.error = status, error[:300] if error else None
            if status is not DeliveryStatus.RECEIVED:
                row.processed_at, row.next_attempt_at = self.clock.now(), None
        return status

    def _apply(self, topic: str, resource: str | None) -> None:
        if topic == UNINSTALLED:
            with self.sessions.begin() as db:
                connection = db.get_one(ConnectionRow, self.sync.connection_id)
                connection.mode = ConnectionMode.READ_ONLY
            return
        if resource is None:
            raise UnsupportedRecordError("the webhook names no record")
        if topic in ORDER_TOPICS:
            self.sync.order(resource)
        elif topic in CUSTOMER_TOPICS:
            self.sync.customer(resource)
        else:
            self._erase(resource)

    def _erase(self, gid: str) -> None:
        # Imported here because privacy covers far more than Shopify.
        from psa.privacy import ErasureBlockedError, erase_customer

        with self.sessions.begin() as db:
            record = db.get(ExternalRecordRow, (self.sync.connection_id, gid))
            if record is not None:
                try:
                    erase_customer(db, self.clock, record.internal_id)
                except ErasureBlockedError as exc:
                    raise TryLaterError(str(exc)) from exc
