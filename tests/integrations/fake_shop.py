"""An in-memory Shopify development store that answers the queries we send.

It checks what the real API documents: idempotency keys on refunds, no over-refunding, no
cancelling twice. It does not prove our queries are valid against the real schema.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx

from psa.integrations.shopify.client import Credentials, ShopifyClients
from tests.policy.helpers import NOW

SECRET = "webhook-secret"
ADDRESS = {
    "address1": "1 Test St",
    "address2": None,
    "city": "Portland",
    "provinceCode": "OR",
    "zip": "97201",
    "countryCodeV2": "US",
}


def bag(cents: int) -> dict[str, Any]:
    return {"shopMoney": {"amount": f"{cents // 100}.{cents % 100:02d}"}}


def page(nodes: list[Any]) -> dict[str, Any]:
    return {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": nodes}


@dataclass
class FakeShop:
    domain: str = field(default_factory=lambda: f"shop-{secrets.token_hex(4)}.myshopify.com")
    development: bool = True
    orders: dict[str, dict[str, Any]] = field(default_factory=dict[str, dict[str, Any]])
    refund_keys: dict[str, str] = field(default_factory=dict[str, str])
    calls: list[str] = field(default_factory=list[str])
    before: Callable[[str], httpx.Response | None] = lambda _operation: None
    after: Callable[[str], httpx.Response | None] = lambda _operation: None
    """Faults: answer instead of the shop, before or after it acted."""

    def clients(self) -> ShopifyClients:
        return ShopifyClients(
            {self.domain: Credentials("token", SECRET)},
            http=httpx.Client(transport=httpx.MockTransport(self.handle)),
            sleep=lambda _s: None,
        )

    def add_order(self, number: int, *, cents: int = 8000, consent: bool = True) -> str:
        gid = f"gid://shopify/Order/{number}"
        self.orders[gid] = {
            "id": gid,
            "updatedAt": _iso(NOW - timedelta(days=5)),
            "processedAt": _iso(NOW - timedelta(days=12)),
            "cancelledAt": None,
            "cancellation": None,
            "currencyCode": "USD",
            "note": None,
            "displayFinancialStatus": "PAID",
            "displayFulfillmentStatus": "FULFILLED",
            "received": cents,
            "totalShippingPriceSet": bag(0),
            "totalTaxSet": bag(0),
            "shippingAddress": dict(ADDRESS),
            "customer": {
                "id": f"gid://shopify/Customer/{number}",
                "displayName": f"Test Buyer {number}",
                "createdAt": _iso(NOW - timedelta(days=400)),
                "updatedAt": _iso(NOW - timedelta(days=5)),
                "defaultEmailAddress": {
                    "emailAddress": f"buyer{number}@example.com",
                    "marketingState": "SUBSCRIBED" if consent else "NOT_SUBSCRIBED",
                    "marketingUpdatedAt": _iso(NOW - timedelta(days=300)),
                },
                "defaultAddress": dict(ADDRESS),
            },
            "lineItems": page(
                [
                    {
                        "id": f"gid://shopify/LineItem/{number}1",
                        "sku": f"SHOP-{number}",
                        "title": "Test Mug",
                        "quantity": 1,
                        "isGiftCard": False,
                        "product": {"productType": "Kitchen", "tags": []},
                        "discountedUnitPriceAfterAllDiscountsSet": bag(cents),
                    }
                ]
            ),
            "fulfillments": [
                {
                    "status": "SUCCESS",
                    "createdAt": _iso(NOW - timedelta(days=10)),
                    "deliveredAt": _iso(NOW - timedelta(days=5)),
                }
            ],
            "refunds": [],
        }
        return gid

    def staff_refund(self, gid: str, cents: int, note: str | None = None) -> str:
        """A refund made in Shopify's own admin, or by our mutation."""
        order = self.orders[gid]
        refund = f"gid://shopify/Refund/{len(order['refunds']) + 1}{gid.rsplit('/', 1)[-1]}"
        order["refunds"].append(
            {
                "id": refund,
                "note": note,
                "createdAt": _iso(NOW),
                "totalRefundedSet": bag(cents),
                "refundLineItems": page([]),
            }
        )
        order["displayFinancialStatus"] = "PARTIALLY_REFUNDED"
        return refund

    def refunded(self, gid: str) -> int:
        return sum(
            int(Decimal(r["totalRefundedSet"]["shopMoney"]["amount"]) * 100)
            for r in self.orders[gid]["refunds"]
        )

    # ------------------------------------------------------------------ HTTP

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert request.url.host == self.domain
        assert request.headers["X-Shopify-Access-Token"] == "token"
        body = json.loads(request.content)
        operation = body["query"].split("(")[0].split("{")[0].split()[1]
        self.calls.append(operation)
        early = self.before(operation)
        if early is not None:
            return early
        data = getattr(self, f"_{operation}")(**body["variables"])
        return self.after(operation) or httpx.Response(200, json={"data": data})

    def _Plan(self) -> Any:
        return {"shop": {"currencyCode": "USD", "plan": {"partnerDevelopment": self.development}}}

    def _view(self, gid: str) -> Any:
        order = self.orders.get(gid)
        if order is None:
            return None
        sale = {
            "id": f"{gid}#sale",
            "kind": "SALE",
            "status": "SUCCESS",
            "gateway": "bogus",
            "amountSet": bag(order["received"]),
            "parentTransaction": None,
        }
        repaid = [
            {
                **sale,
                "id": r["id"],
                "kind": "REFUND",
                "amountSet": r["totalRefundedSet"],
                "parentTransaction": {"id": sale["id"]},
            }
            for r in order["refunds"]
        ]
        return {
            **order,
            "totalReceivedSet": bag(order["received"]),
            "totalRefundedSet": bag(self.refunded(gid)),
            "transactions": [sale, *repaid],
        }

    def _OneOrder(self, id: str) -> Any:
        return {"order": self._view(id)}

    _OrderState = _OneOrder

    def _OneCustomer(self, id: str) -> Any:
        found = [o["customer"] for o in self.orders.values() if o["customer"]["id"] == id]
        return {"customer": found[0] if found else None}

    def _OrderIds(self, first: int, after: str | None, query: str | None = None) -> Any:
        ids = sorted(self.orders)
        if query:
            since = datetime.fromisoformat(query.split("'")[1])
            ids = [i for i in ids if datetime.fromisoformat(self.orders[i]["updatedAt"]) >= since]
        start = int(after or 0)
        chosen = ids[start : start + first]
        more = start + first < len(ids)
        info = {"hasNextPage": more, "endCursor": str(start + len(chosen))}
        return {"orders": {"pageInfo": info, "nodes": [{"id": i} for i in chosen]}}

    def _Variants(self, first: int, after: str | None) -> Any:
        variant = {
            "id": "gid://shopify/ProductVariant/1",
            "sku": "SHOP-1",
            "price": "80.00",
            "updatedAt": _iso(NOW),
            "inventoryQuantity": 4,
            "inventoryItem": {"unitCost": {"amount": "61.50"}},
            "product": {"title": "Test Mug", "productType": "Kitchen", "isGiftCard": False},
        }
        return {"productVariants": page([variant])}

    def _Refund(self, input: dict[str, Any], key: str) -> Any:
        def answer(refund: str | None, *errors: str) -> Any:
            found = [{"field": None, "message": e} for e in errors]
            return {
                "refundCreate": {"refund": {"id": refund} if refund else None, "userErrors": found}
            }

        if key in self.refund_keys:
            return answer(self.refund_keys[key])
        assert input["allowOverRefunding"] is False
        gid = input["orderId"]
        cents = sum(int(Decimal(t["amount"]) * 100) for t in input["transactions"])
        if self.refunded(gid) + cents > self.orders[gid]["received"]:
            return answer(None, "Refund amount exceeds what is refundable")
        self.refund_keys[key] = self.staff_refund(gid, cents, input["note"])
        return answer(self.refund_keys[key])

    def _Cancel(self, orderId: str, note: str) -> Any:
        order = self.orders[orderId]
        errors: list[dict[str, Any]] = []
        if order["cancelledAt"]:
            errors.append({"field": None, "message": "already cancelled", "code": "INVALID"})
        else:
            order["cancelledAt"], order["cancellation"] = _iso(NOW), {"staffNote": note}
        return {"orderCancel": {"job": None, "orderCancelUserErrors": errors}}

    def _Address(self, input: dict[str, Any]) -> Any:
        new = dict(input["shippingAddress"])
        new["countryCodeV2"] = new.pop("countryCode")
        self.orders[input["id"]]["shippingAddress"] = new
        return {"orderUpdate": {"order": {"id": input["id"]}, "userErrors": []}}


def _iso(at: datetime) -> str:
    return at.isoformat()


def signed(
    topic: str, body: dict[str, Any], webhook_id: str, shop: str
) -> tuple[dict[str, str], bytes]:
    raw = json.dumps(body).encode()
    digest = hmac.digest(SECRET.encode(), raw, hashlib.sha256)
    headers = {
        "x-shopify-topic": topic,
        "x-shopify-shop-domain": shop,
        "x-shopify-webhook-id": webhook_id,
        "x-shopify-hmac-sha256": base64.b64encode(digest).decode(),
    }
    return headers, raw
