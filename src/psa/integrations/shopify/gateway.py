"""Policy-approved writes to Shopify, behind the interfaces the executor already uses.

Every write carries our idempotency key in a place it can be read back from (the refund note or
the cancellation's staff note), so an unanswered request can be looked up instead of repeated.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from psa.integrations.shopify.client import ShopifyClient, ShopifyClients
from psa.integrations.shopify.mapping import (
    REF_PREFIX,
    Json,
    cents,
    parse_ref,
    to_shopify_address,
)
from psa.tools.errors import ToolFailure
from psa.tools.payments import PaymentsGateway, RefundReceipt

STATE_QUERY = """query OrderState($id: ID!) { order(id: $id) { id cancelledAt
  cancellation { staffNote }
  shippingAddress { address1 address2 city provinceCode zip countryCodeV2 }
  refunds(first: 100) { id note totalRefundedSet { shopMoney { amount } } }
  transactions(first: 100) { id kind status gateway amountSet { shopMoney { amount } }
    parentTransaction { id } } } }"""
REFUND_MUTATION = """mutation Refund($input: RefundInput!, $key: String!) {
  refundCreate(input: $input) @idempotent(key: $key) {
    refund { id } userErrors { field message } } }"""
CANCEL_MUTATION = """mutation Cancel($orderId: ID!, $note: String!) {
  orderCancel(orderId: $orderId, reason: CUSTOMER, restock: true, notifyCustomer: false,
    refundMethod: { originalPaymentMethodsRefund: true }, staffNote: $note) {
    job { id done } orderCancelUserErrors { field message code } } }"""
ADDRESS_MUTATION = """mutation Address($input: OrderInput!) {
  orderUpdate(input: $input) { order { id } userErrors { field message } } }"""
NAME = "shopify"
CANCEL_POLLS = 5


def _note(key: str) -> str:
    return f"psa:{key}"


def _reject(errors: list[Json]) -> None:
    if errors:
        why = "; ".join(str(e["message"]) for e in errors)
        raise ToolFailure("shopify_rejected", f"Shopify refused the change: {why}"[:300])


@dataclass
class ShopifyWrites:
    """Payments and order changes for Shopify orders; other orders go to `fallback`."""

    clients: ShopifyClients
    fallback: PaymentsGateway
    sleep: Callable[[float], None] = field(default=time.sleep)

    @property
    def name(self) -> str:
        return self.fallback.name

    def refund(
        self, *, payment_intent_id: str | None, amount_cents: int, idempotency_key: str
    ) -> RefundReceipt:
        if not _is_shopify(payment_intent_id):
            return self.fallback.refund(
                payment_intent_id=payment_intent_id,
                amount_cents=amount_cents,
                idempotency_key=idempotency_key,
            )
        client, gid = self._target(payment_intent_id)
        state = _state(client, gid)
        done = _find(state, idempotency_key)
        if done is not None:
            return done
        result = client.mutate(
            REFUND_MUTATION,
            key=str(uuid.uuid5(uuid.NAMESPACE_URL, idempotency_key)),
            input={
                "orderId": gid,
                "note": _note(idempotency_key),
                "notify": False,
                "allowOverRefunding": False,
                "transactions": _split(state, amount_cents),
            },
        )["refundCreate"]
        _reject(result["userErrors"])
        return RefundReceipt(result["refund"]["id"], amount_cents, NAME)

    def release(
        self, *, payment_intent_id: str | None, amount_cents: int, idempotency_key: str
    ) -> RefundReceipt:
        if not _is_shopify(payment_intent_id):
            return self.fallback.release(
                payment_intent_id=payment_intent_id,
                amount_cents=amount_cents,
                idempotency_key=idempotency_key,
            )
        client, gid = self._target(payment_intent_id)
        done = _find(_state(client, gid), idempotency_key)
        if done is not None:
            return done
        result = client.mutate(CANCEL_MUTATION, orderId=gid, note=_note(idempotency_key))
        _reject(result["orderCancel"]["orderCancelUserErrors"])
        for attempt in range(CANCEL_POLLS):
            # Shopify cancels in the background.
            done = _find(_state(client, gid), idempotency_key)
            if done is not None:
                return RefundReceipt(done.refund_id, amount_cents, NAME)
            self.sleep(0.5 * (attempt + 1))
        raise ToolFailure("timeout", "Shopify hasn't finished cancelling yet", retryable=True)

    def find(self, *, payment_intent_id: str | None, idempotency_key: str) -> RefundReceipt | None:
        if not _is_shopify(payment_intent_id):
            return self.fallback.find(
                payment_intent_id=payment_intent_id, idempotency_key=idempotency_key
            )
        client, gid = self._target(payment_intent_id)
        return _find(_state(client, gid), idempotency_key)

    def update_address(self, *, order_ref: str, address: Json) -> Json:
        client, gid = self._target(order_ref)
        result = client.mutate(
            ADDRESS_MUTATION, input={"id": gid, "shippingAddress": to_shopify_address(address)}
        )
        _reject(result["orderUpdate"]["userErrors"])
        return {"order": gid}

    def has_address(self, *, order_ref: str, address: Json) -> bool:
        client, gid = self._target(order_ref)
        current = _state(client, gid)["shippingAddress"] or {}
        wanted = to_shopify_address(address)
        wanted["countryCodeV2"] = wanted.pop("countryCode")
        return all((current.get(k) or None) == (v or None) for k, v in wanted.items())

    def _target(self, ref: str | None) -> tuple[ShopifyClient, str]:
        assert ref is not None
        shop, gid = parse_ref(ref)
        return self.clients.get(shop), gid


def _is_shopify(ref: str | None) -> bool:
    return ref is not None and ref.startswith(REF_PREFIX)


def _state(client: ShopifyClient, gid: str) -> Json:
    order = client.query(STATE_QUERY, id=gid)["order"]
    if order is None:
        raise ToolFailure("not_found", "the order no longer exists in Shopify")
    return order


def _find(state: Json, key: str) -> RefundReceipt | None:
    note = _note(key)
    for refund in state["refunds"]:
        if refund["note"] == note:
            amount = cents(refund["totalRefundedSet"]["shopMoney"]["amount"])
            return RefundReceipt(refund["id"], amount, NAME)
    if state["cancelledAt"] and (state["cancellation"] or {}).get("staffNote") == note:
        return RefundReceipt(f"{state['id']}#cancelled", 0, NAME)
    return None


def _split(state: Json, amount_cents: int) -> list[Json]:
    """Spread the refund over the order's payments, never beyond what each has left."""
    left: dict[str, int] = {}
    gateways: dict[str, str] = {}
    for t in state["transactions"]:
        value = cents(t["amountSet"]["shopMoney"]["amount"])
        if t["kind"] in {"SALE", "CAPTURE"} and t["status"] == "SUCCESS":
            left[t["id"]] = left.get(t["id"], 0) + value
            gateways[t["id"]] = t["gateway"]
        elif t["kind"] == "REFUND" and t["status"] in {"SUCCESS", "PENDING"}:
            parent = str((t["parentTransaction"] or {}).get("id"))
            left[parent] = left.get(parent, 0) - value
    parts: list[Json] = []
    for payment, gateway in gateways.items():
        part = min(amount_cents, max(0, left[payment]))
        if part:
            amount_cents -= part
            parts.append(
                {
                    "orderId": state["id"],
                    "parentId": payment,
                    "gateway": gateway,
                    "kind": "REFUND",
                    "amount": f"{part // 100}.{part % 100:02d}",
                }
            )
    if amount_cents:
        raise ToolFailure("shopify_rejected", "the refund is more than Shopify has left to refund")
    return parts
