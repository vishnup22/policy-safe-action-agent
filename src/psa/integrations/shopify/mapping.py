"""Turns Shopify records into ours. Anything that can't be mapped exactly is refused."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from psa.domain import ItemCategory, OrderStatus

Json = dict[str, Any]
FINAL_SALE_TAG = "final-sale"
REF_PREFIX = "shopify:"


class UnsupportedRecordError(ValueError):
    """The record needs something we don't model, so it isn't imported."""


def order_ref(shop: str, gid: str) -> str:
    """Stored as the order's payment reference; names the shop so writes reach the right one."""
    return f"{REF_PREFIX}{shop}:{gid}"


def parse_ref(ref: str) -> tuple[str, str]:
    shop, gid = ref.removeprefix(REF_PREFIX).split(":", 1)
    return shop, gid


def internal_id(prefix: str, connection_id: str, gid: str) -> str:
    return f"{prefix}_{hashlib.sha256(f'{connection_id}|{gid}'.encode()).hexdigest()[:20]}"


def cents(amount: str) -> int:
    value = Decimal(amount) * 100
    if value != value.to_integral_value():
        raise UnsupportedRecordError(f"amount {amount} has fractions of a cent")
    return int(value)


def money(bag: Json | None) -> int:
    return cents(bag["shopMoney"]["amount"]) if bag else 0


def when(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def nodes(connection: Json, what: str) -> list[Json]:
    if connection["pageInfo"]["hasNextPage"]:
        raise UnsupportedRecordError(f"too many {what} on one record")
    return connection["nodes"]


def address(source: Json | None) -> Json:
    if source is None or not source.get("address1"):
        raise UnsupportedRecordError("no shipping address")
    return {
        "line1": source["address1"],
        "line2": source.get("address2") or None,
        "city": source.get("city") or "unknown",
        "region": source.get("provinceCode") or "n/a",
        "postal_code": source.get("zip") or "n/a",
        "country": source["countryCodeV2"],
    }


def to_shopify_address(ours: Json) -> Json:
    return {
        "address1": ours["line1"],
        "address2": ours.get("line2"),
        "city": ours["city"],
        "provinceCode": ours["region"],
        "zip": ours["postal_code"],
        "countryCode": ours["country"],
    }


def category(product_type: str | None, *, gift_card: bool = False) -> ItemCategory:
    """Shops name their own product types. Unknown ones become `home`, which has no special rule;
    gift cards and final sale, which do, come from Shopify's own flag and the product tag."""
    if gift_card:
        return ItemCategory.GIFT_CARD
    try:
        return ItemCategory((product_type or "").strip().lower().replace(" ", "_"))
    except ValueError:
        return ItemCategory.HOME


@dataclass(frozen=True)
class RefundRecord:
    gid: str
    amount_cents: int
    skus: tuple[str, ...]
    created_at: datetime


@dataclass(frozen=True)
class OrderRecord:
    gid: str
    updated_at: datetime
    customer: Json
    values: Json
    items: tuple[Json, ...]
    refunds: tuple[RefundRecord, ...]


def map_order(node: Json) -> OrderRecord:
    if node["currencyCode"] != "USD":
        raise UnsupportedRecordError(f"currency {node['currencyCode']} isn't supported")
    if not node["customer"]:
        raise UnsupportedRecordError("the order has no customer")
    paid, refunded = money(node["totalReceivedSet"]), money(node["totalRefundedSet"])
    if refunded > paid:
        raise UnsupportedRecordError("more was refunded than received")
    shipped, delivered = _shipping(node["fulfillments"])
    placed = when(node["processedAt"])
    updated = when(node["updatedAt"])
    assert placed is not None
    assert updated is not None
    return OrderRecord(
        gid=node["id"],
        updated_at=updated,
        customer=node["customer"],
        values={
            "status": _status(node, paid, refunded, shipped, delivered),
            "currency": "USD",
            "shipping_cents": money(node["totalShippingPriceSet"]),
            "tax_cents": money(node["totalTaxSet"]),
            "amount_paid_cents": paid,
            "amount_refunded_cents": refunded,
            "shipping_address": address(node["shippingAddress"]),
            "placed_at": placed,
            "shipped_at": shipped,
            "delivered_at": delivered,
            "notes": node["note"],
        },
        items=tuple(_item(line) for line in nodes(node["lineItems"], "line items")),
        refunds=tuple(_refund(refund) for refund in node["refunds"]),
    )


def _item(line: Json) -> Json:
    product = line["product"] or {}
    return {
        "sku": line["sku"] or line["id"].rsplit("/", 1)[-1],
        "name": line["title"],
        "category": category(product.get("productType"), gift_card=line["isGiftCard"]),
        "quantity": line["quantity"],
        "unit_price_cents": money(line["discountedUnitPriceAfterAllDiscountsSet"]),
        "final_sale": FINAL_SALE_TAG in product.get("tags", []),
    }


def _refund(refund: Json) -> RefundRecord:
    created = when(refund["createdAt"])
    assert created is not None
    return RefundRecord(
        refund["id"],
        money(refund["totalRefundedSet"]),
        tuple(
            line["lineItem"]["sku"]
            for line in nodes(refund["refundLineItems"], "refunded items")
            if line["lineItem"]["sku"]
        ),
        created,
    )


def _shipping(fulfillments: list[Json]) -> tuple[datetime | None, datetime | None]:
    """(first shipped, last delivered). Delivered only once every parcel has arrived."""
    sent = [f for f in fulfillments if f["status"] == "SUCCESS"]
    shipped = min((t for f in sent if (t := when(f["createdAt"]))), default=None)
    arrivals = [when(f["deliveredAt"]) for f in sent]
    delivered = max((t for t in arrivals if t), default=None)
    return shipped, delivered if all(arrivals) else None


def _status(
    node: Json, paid: int, refunded: int, shipped: datetime | None, delivered: datetime | None
) -> OrderStatus:
    if node["cancelledAt"]:
        return OrderStatus.CANCELLED
    if refunded:
        return OrderStatus.REFUNDED if refunded >= paid else OrderStatus.PARTIALLY_REFUNDED
    if delivered and node["displayFulfillmentStatus"] == "FULFILLED":
        return OrderStatus.DELIVERED
    if shipped:
        return OrderStatus.SHIPPED
    return OrderStatus.PAID if node["displayFinancialStatus"] == "PAID" else OrderStatus.PLACED
