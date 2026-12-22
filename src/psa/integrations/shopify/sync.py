"""Brings Shopify records into our tables.

Shopify is always read again rather than trusting webhook contents, so late, repeated and
reordered webhooks all end in the same state. Data read before one of our own changes finished
is thrown away and read again later.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from psa.clock import Clock
from psa.domain import CustomerTier
from psa.executor import Executor
from psa.integrations.shopify.client import ShopifyClient
from psa.integrations.shopify.mapping import (
    Json,
    OrderRecord,
    UnsupportedRecordError,
    address,
    category,
    cents,
    internal_id,
    map_order,
    order_ref,
    when,
)
from psa.store.models import CustomerRow, IdempotencyKeyRow, OrderItemRow, OrderRow, RefundRow
from psa.store.platform import ConnectionRow, ConsentRow, ExternalRecordRow, ProductRow

PAGE = 20
OVERLAP = timedelta(minutes=5)
NO_CONSENT_CHANGE = "NOT_SUBSCRIBED"

_CUSTOMER = """id displayName createdAt updatedAt
  defaultEmailAddress { emailAddress marketingState marketingUpdatedAt }
  defaultAddress { address1 address2 city provinceCode zip countryCodeV2 }"""
_ORDER = f"""id updatedAt processedAt cancelledAt currencyCode note
  displayFinancialStatus displayFulfillmentStatus
  totalReceivedSet {{ shopMoney {{ amount }} }} totalRefundedSet {{ shopMoney {{ amount }} }}
  totalShippingPriceSet {{ shopMoney {{ amount }} }} totalTaxSet {{ shopMoney {{ amount }} }}
  shippingAddress {{ address1 address2 city provinceCode zip countryCodeV2 }}
  customer {{ {_CUSTOMER} }}
  lineItems(first: 100) {{ pageInfo {{ hasNextPage }} nodes {{
    id sku title quantity isGiftCard product {{ productType tags }}
    discountedUnitPriceAfterAllDiscountsSet {{ shopMoney {{ amount }} }} }} }}
  fulfillments(first: 50) {{ status createdAt deliveredAt }}
  refunds(first: 100) {{ id createdAt totalRefundedSet {{ shopMoney {{ amount }} }}
    refundLineItems(first: 100) {{ pageInfo {{ hasNextPage }}
      nodes {{ lineItem {{ sku }} }} }} }}"""
ORDER_QUERY = f"query OneOrder($id: ID!) {{ order(id: $id) {{ {_ORDER} }} }}"
CUSTOMER_QUERY = f"query OneCustomer($id: ID!) {{ customer(id: $id) {{ {_CUSTOMER} }} }}"
ORDER_IDS_QUERY = """query OrderIds($first: Int!, $after: String, $query: String) {
  orders(first: $first, after: $after, query: $query, sortKey: UPDATED_AT) {
    pageInfo { hasNextPage endCursor } nodes { id } } }"""
PRODUCTS_QUERY = """query Variants($first: Int!, $after: String) {
  productVariants(first: $first, after: $after) { pageInfo { hasNextPage endCursor } nodes {
    id sku price updatedAt inventoryQuantity inventoryItem { unitCost { amount } }
    product { title productType isGiftCard } } } }"""


class TryLaterError(RuntimeError):
    """One of our own changes to this record is unfinished or just finished."""


@dataclass
class ShopifySync:
    sessions: sessionmaker[Session]
    """Scoped to the connection's tenant."""
    clock: Clock
    client: ShopifyClient
    connection_id: str

    # ------------------------------------------------------------------ orders

    def order(self, gid: str) -> str | None:
        """Fetch one order and store it. Returns our id, or None if it no longer exists."""
        started = self.clock.now()
        node = self.client.query(ORDER_QUERY, id=gid)["order"]
        if node is None:
            return None
        record = map_order(node)
        order_id = internal_id("ord", self.connection_id, gid)
        with self.sessions.begin() as db:
            customer_id = self._customer(db, record.customer, record.values["shipping_address"])
            row = db.get(OrderRow, order_id, with_for_update=True)
            if row is not None:
                self._refuse_if_changed(db, order_id, started)
            self._store_order(db, order_id, customer_id, record, row)
            self._remember(db, gid, "order", order_id, record.updated_at)
        return order_id

    def _refuse_if_changed(self, db: Session, order_id: str, started: datetime) -> None:
        resource = f"order:{order_id}"
        if Executor.busy(db, resource):
            raise TryLaterError("a change to this order is in progress")
        latest = db.scalar(
            select(IdempotencyKeyRow.updated_at)
            .where(
                IdempotencyKeyRow.resource == resource,
                IdempotencyKeyRow.external_receipt.is_not(None),
            )
            .order_by(IdempotencyKeyRow.updated_at.desc())
            .limit(1)
        )
        if latest is not None and latest > started:
            raise TryLaterError("this order changed while it was being read")

    def _store_order(
        self,
        db: Session,
        order_id: str,
        customer_id: str,
        record: OrderRecord,
        row: OrderRow | None,
    ) -> None:
        values = {**record.values, "customer_id": customer_id}
        if row is None:
            row = OrderRow(
                order_id=order_id,
                payment_intent_id=order_ref(self.client.shop, record.gid),
                **values,
            )
            db.add(row)
        else:
            for name, value in values.items():
                setattr(row, name, value)
        db.flush()
        db.execute(delete(OrderItemRow).where(OrderItemRow.order_id == order_id))
        db.add_all(
            OrderItemRow(order_id=order_id, position=n, **item)
            for n, item in enumerate(record.items)
        )
        known = set(
            db.scalars(select(RefundRow.stripe_refund_id).where(RefundRow.order_id == order_id))
        )
        for refund in record.refunds:
            # Refunds made in Shopify count towards our cumulative limits too.
            if refund.gid in known or refund.amount_cents <= 0:
                continue
            db.add(
                RefundRow(
                    refund_id=internal_id("rfd", self.connection_id, refund.gid),
                    order_id=order_id,
                    amount_cents=refund.amount_cents,
                    item_skus=list(refund.skus),
                    reason="refunded in Shopify",
                    stripe_refund_id=refund.gid,
                    idempotency_key=f"shopify:{self.connection_id}:{refund.gid}",
                    intent_id="external",
                    created_at=refund.created_at,
                )
            )
        db.flush()

    # ------------------------------------------------------------------ customers

    def customer(self, gid: str) -> str | None:
        node = self.client.query(CUSTOMER_QUERY, id=gid)["customer"]
        if node is None:
            return None
        with self.sessions.begin() as db:
            return self._customer(db, node, None)

    def _customer(self, db: Session, node: Json, fallback: Json | None) -> str:
        contact = node["defaultEmailAddress"]
        if not contact or not contact["emailAddress"]:
            raise UnsupportedRecordError("the customer has no email address")
        email = contact["emailAddress"].lower()
        # One sync of a customer at a time. The row lock below leaves foreign-key checks alone;
        # a full lock would deadlock with transactions that only refer to the customer.
        db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(node["id"], 0))))
        row = db.scalars(
            select(CustomerRow).where(CustomerRow.email == email).with_for_update(key_share=True)
        ).one_or_none()
        home = address(node["defaultAddress"]) if node["defaultAddress"] else fallback
        customer_id = internal_id("cus", self.connection_id, node["id"])
        if row is None:
            row = db.get(CustomerRow, customer_id, with_for_update={"key_share": True})
        if row is None:
            if home is None:
                raise UnsupportedRecordError("the customer has no address")
            row = CustomerRow(
                customer_id=customer_id,
                email=email,
                full_name=node["displayName"],
                tier=CustomerTier.STANDARD,
                created_at=when(node["createdAt"]),
                default_address=home,
            )
            db.add(row)
        else:
            row.email, row.full_name = email, node["displayName"]
            row.default_address = home or row.default_address
        db.flush()
        self._consent(db, row.customer_id, contact)
        updated = when(node["updatedAt"])
        assert updated is not None
        self._remember(db, node["id"], "customer", row.customer_id, updated)
        return row.customer_id

    def _consent(self, db: Session, customer_id: str, contact: Json) -> None:
        """Shopify's answer replaces ours only when it is newer, so an opt-out here stays."""
        changed = when(contact["marketingUpdatedAt"])
        granted = contact["marketingState"] == "SUBSCRIBED"
        row = db.get(ConsentRow, (customer_id, "email"), with_for_update=True)
        if row is None:
            db.add(
                ConsentRow(
                    customer_id=customer_id,
                    channel="email",
                    granted=granted,
                    source="shopify",
                    updated_at=changed or self.clock.now(),
                )
            )
        elif (changed is not None and changed > row.updated_at) or (
            row.granted and not granted and row.source == "shopify"
        ):
            row.granted, row.source = granted, "shopify"
            row.updated_at = changed or self.clock.now()

    # ------------------------------------------------------------------ bulk

    def orders(self, *, max_pages: int = 50) -> dict[str, int]:
        """Every order changed since the last full pass, one page at a time."""
        started = self.clock.now()
        with self.sessions() as db:
            state = dict(db.get_one(ConnectionRow, self.connection_id).sync_state)
        since = state.get("orders_since")
        variables: dict[str, Any] = {"first": PAGE, "after": state.get("orders_cursor")}
        if since:
            variables["query"] = f"updated_at:>='{since}'"
        counts = {"stored": 0, "unsupported": 0, "later": 0}
        for _ in range(max_pages):
            page = self.client.query(ORDER_IDS_QUERY, **variables)["orders"]
            for node in page["nodes"]:
                try:
                    counts["stored"] += self.order(node["id"]) is not None
                except UnsupportedRecordError:
                    counts["unsupported"] += 1
                except TryLaterError:
                    # Our own change will bring its own webhook, and the overlap covers the rest.
                    counts["later"] += 1
            variables["after"] = page["pageInfo"]["endCursor"]
            if not page["pageInfo"]["hasNextPage"]:
                # The pass may have spanned several calls; the next one starts where it began.
                began = state.get("orders_began") or started.isoformat()
                state = {
                    "orders_since": (datetime.fromisoformat(began) - OVERLAP).isoformat(),
                }
                self._save(state)
                return counts
            state["orders_cursor"] = variables["after"]
            state.setdefault("orders_began", started.isoformat())
            self._save(state)
        return counts

    def products(self) -> int:
        count, after = 0, None
        while True:
            page = self.client.query(PRODUCTS_QUERY, first=100, after=after)["productVariants"]
            with self.sessions.begin() as db:
                for node in page["nodes"]:
                    count += self._product(db, node)
            if not page["pageInfo"]["hasNextPage"]:
                return count
            after = page["pageInfo"]["endCursor"]

    def _product(self, db: Session, node: Json) -> bool:
        sku = node["sku"]
        if not sku:
            return False
        updated = when(node["updatedAt"])
        assert updated is not None
        row = db.scalars(select(ProductRow).where(ProductRow.sku == sku)).one_or_none()
        if row is None:
            row = ProductRow(product_id=internal_id("prd", self.connection_id, node["id"]), sku=sku)
            db.add(row)
        product, unit_cost = node["product"], node["inventoryItem"]["unitCost"]
        row.name = product["title"]
        row.category = category(product["productType"], gift_card=product["isGiftCard"]).value
        row.price_cents = cents(node["price"])
        row.cost_cents = cents(unit_cost["amount"]) if unit_cost else None
        row.stock = node["inventoryQuantity"]
        row.updated_at = updated
        db.flush()
        self._remember(db, node["id"], "product", sku, updated)
        return True

    # ------------------------------------------------------------------ helpers

    def _save(self, state: Json) -> None:
        with self.sessions.begin() as db:
            row = db.get_one(ConnectionRow, self.connection_id, with_for_update=True)
            row.sync_state, row.synced_at = state, self.clock.now()

    def _remember(self, db: Session, gid: str, kind: str, ours: str, version: datetime) -> None:
        row = db.get(ExternalRecordRow, (self.connection_id, gid))
        if row is None:
            row = ExternalRecordRow(
                connection_id=self.connection_id, external_id=gid, kind=kind, internal_id=ours
            )
            db.add(row)
        row.internal_id, row.version_at, row.synced_at = ours, version, self.clock.now()
        db.flush()
