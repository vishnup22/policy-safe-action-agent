"""Commerce facts: every value a commerce policy may read, resolved from the system of record."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Protocol

from psa.domain import (
    ActionName,
    Customer,
    IssueRefundArgs,
    IssueStoreCreditArgs,
    ItemCategory,
    Order,
    OrderItem,
    OrderStatus,
    PastRefund,
    ScheduleFollowUpArgs,
    UpdateAddressArgs,
)
from psa.policy.facts import FactContext, FactSpec, FactType, FactValue, MissingFact

SECONDS_PER_DAY = 86_400
STORE_CREDIT_WINDOW = timedelta(days=30)

ORDER_ACTIONS: frozenset[ActionName] = frozenset(ActionName) - {ActionName.ESCALATE_TO_HUMAN}
"""Actions whose args can reference an order (order_id may be optional for some)."""


class FactSource(Protocol):
    """Read-only access to the commerce system of record."""

    def get_order(self, order_id: str) -> Order | None: ...

    def get_customer(self, customer_id: str) -> Customer | None: ...

    def store_credit_issued_cents(self, customer_id: str, since: datetime) -> int: ...

    def refunds_for_order(self, order_id: str) -> Sequence[PastRefund]: ...


def _order_id(ctx: FactContext) -> str | None:
    order_id: object = getattr(ctx.intent.args, "order_id", None)
    return order_id if isinstance(order_id, str) else None


def _get_order(ctx: FactContext) -> Order | MissingFact:
    order_id = _order_id(ctx)
    if order_id is None:
        return MissingFact("intent does not reference an order")
    source: FactSource = ctx.source
    order = ctx.once(("order", order_id), lambda: source.get_order(order_id))
    return order if order is not None else MissingFact(f"order {order_id} not found")


def _session_customer(ctx: FactContext) -> Customer | MissingFact:
    customer_id = ctx.session.customer_id
    if customer_id is None:
        return MissingFact("session has no customer")
    source: FactSource = ctx.source
    customer = ctx.once(("customer", customer_id), lambda: source.get_customer(customer_id))
    return customer if customer is not None else MissingFact("session customer not found")


def _past_refunds(ctx: FactContext, order_id: str) -> tuple[PastRefund, ...]:
    source: FactSource = ctx.source
    return ctx.once(("refunds", order_id), lambda: tuple(source.refunds_for_order(order_id)))


def _targeted_items(ctx: FactContext) -> tuple[OrderItem, ...] | MissingFact:
    args = ctx.intent.args
    order = _get_order(ctx)
    if isinstance(order, MissingFact):
        return order
    if not isinstance(args, IssueRefundArgs) or not args.item_skus:
        return order.items
    by_sku = {item.sku: item for item in order.items}
    if any(sku not in by_sku for sku in args.item_skus):
        return MissingFact("refund references SKUs not in the order")
    return tuple(by_sku[sku] for sku in args.item_skus)


def _intent_amount(ctx: FactContext) -> FactValue | MissingFact:
    args = ctx.intent.args
    if isinstance(args, IssueRefundArgs | IssueStoreCreditArgs):
        return args.amount_cents
    return MissingFact("action has no amount")


def _items_in_order(ctx: FactContext) -> FactValue | MissingFact:
    args = ctx.intent.args
    order = _get_order(ctx)
    if isinstance(order, MissingFact):
        return order
    if not isinstance(args, IssueRefundArgs):
        return MissingFact("action has no item list")
    skus = {item.sku for item in order.items}
    return all(sku in skus for sku in args.item_skus)


def _includes_final_sale(ctx: FactContext) -> FactValue | MissingFact:
    items = _targeted_items(ctx)
    if isinstance(items, MissingFact):
        return items
    return any(item.final_sale for item in items)


def _includes_gift_card(ctx: FactContext) -> FactValue | MissingFact:
    items = _targeted_items(ctx)
    if isinstance(items, MissingFact):
        return items
    return any(item.category is ItemCategory.GIFT_CARD for item in items)


def _address_country_changed(ctx: FactContext) -> FactValue | MissingFact:
    args = ctx.intent.args
    order = _get_order(ctx)
    if isinstance(order, MissingFact):
        return order
    if not isinstance(args, UpdateAddressArgs):
        return MissingFact("action has no new address")
    return args.new_address.country != order.shipping_address.country


def _follow_up_hours_ahead(ctx: FactContext) -> FactValue | MissingFact:
    args = ctx.intent.args
    if not isinstance(args, ScheduleFollowUpArgs):
        return MissingFact("action has no due time")
    return int((args.due_at - ctx.now).total_seconds() // 3600)


def _order_exists(ctx: FactContext) -> FactValue | MissingFact:
    if _order_id(ctx) is None:
        return MissingFact("intent does not reference an order")
    return not isinstance(_get_order(ctx), MissingFact)


def _order_status(ctx: FactContext) -> FactValue | MissingFact:
    order = _get_order(ctx)
    return order if isinstance(order, MissingFact) else order.status.value


def _order_owned(ctx: FactContext) -> FactValue | MissingFact:
    order = _get_order(ctx)
    if isinstance(order, MissingFact):
        return order
    return ctx.session.customer_id is not None and order.customer_id == ctx.session.customer_id


def _days_since_delivery(ctx: FactContext) -> FactValue | MissingFact:
    order = _get_order(ctx)
    if isinstance(order, MissingFact):
        return order
    if order.delivered_at is None:
        return MissingFact("order has not been delivered")
    elapsed = (ctx.now - order.delivered_at).total_seconds()
    if elapsed < 0:
        return MissingFact("delivery time is in the future (inconsistent record)")
    return int(elapsed // SECONDS_PER_DAY)


def _amount_refundable(ctx: FactContext) -> FactValue | MissingFact:
    order = _get_order(ctx)
    return order if isinstance(order, MissingFact) else order.amount_refundable_cents


_SHIPPED_STATUSES = frozenset(
    {
        OrderStatus.SHIPPED,
        OrderStatus.DELIVERED,
        OrderStatus.PARTIALLY_REFUNDED,
        OrderStatus.REFUNDED,
    }
)


def _order_shipped(ctx: FactContext) -> FactValue | MissingFact:
    order = _get_order(ctx)
    if isinstance(order, MissingFact):
        return order
    return order.shipped_at is not None or order.status in _SHIPPED_STATUSES


def _customer_tier(ctx: FactContext) -> FactValue | MissingFact:
    customer = _session_customer(ctx)
    return customer if isinstance(customer, MissingFact) else customer.tier.value


def _store_credit_30d(ctx: FactContext) -> FactValue | MissingFact:
    customer = _session_customer(ctx)
    if isinstance(customer, MissingFact):
        return customer
    return ctx.source.store_credit_issued_cents(customer.customer_id, ctx.now - STORE_CREDIT_WINDOW)


def _store_credit_after_intent(ctx: FactContext) -> FactValue | MissingFact:
    issued = _store_credit_30d(ctx)
    amount = _intent_amount(ctx)
    if isinstance(issued, MissingFact):
        return issued
    if isinstance(amount, MissingFact):
        return amount
    return int(issued) + int(amount)


def _refunded_after_intent(ctx: FactContext) -> FactValue | MissingFact:
    order = _get_order(ctx)
    if isinstance(order, MissingFact):
        return order
    amount = _intent_amount(ctx)
    if isinstance(amount, MissingFact):
        return amount
    return order.amount_refunded_cents + int(amount)


def _never_refundable(item: OrderItem) -> bool:
    return item.final_sale or item.category is ItemCategory.GIFT_CARD


def _max_refundable(ctx: FactContext) -> FactValue | MissingFact:
    """The most this request may refund: money left, less non-refundable items, and no more
    than the named items cost after earlier refunds that named them."""
    args = ctx.intent.args
    order = _get_order(ctx)
    items = _targeted_items(ctx)
    if isinstance(order, MissingFact):
        return order
    if isinstance(items, MissingFact):
        return items
    excluded = sum(i.line_total_cents for i in order.items if _never_refundable(i))
    limit = order.amount_paid_cents - excluded - order.amount_refunded_cents
    if isinstance(args, IssueRefundArgs) and args.item_skus:
        named = set(args.item_skus)
        value = sum(i.line_total_cents for i in items if not _never_refundable(i))
        if named == {i.sku for i in order.items}:
            value += order.shipping_cents + order.tax_cents
        already = sum(
            r.amount_cents
            for r in _past_refunds(ctx, order.order_id)
            if named.intersection(r.item_skus)
        )
        limit = min(limit, value - already)
    return max(0, limit)


def _matching_refund_exists(ctx: FactContext) -> FactValue | MissingFact:
    args = ctx.intent.args
    order = _get_order(ctx)
    if isinstance(order, MissingFact):
        return order
    if not isinstance(args, IssueRefundArgs):
        return MissingFact("action is not a refund")
    wanted = (args.amount_cents, frozenset(args.item_skus))
    return any(
        (r.amount_cents, frozenset(r.item_skus)) == wanted
        for r in _past_refunds(ctx, order.order_id)
    )


def _has_order(ctx: FactContext) -> FactValue | MissingFact:
    return _order_id(ctx) is not None


def _targets_session_customer(ctx: FactContext) -> FactValue | MissingFact:
    args = ctx.intent.args
    if not isinstance(args, IssueStoreCreditArgs):
        return MissingFact("action has no target customer")
    return ctx.session.customer_id is not None and args.customer_id == ctx.session.customer_id


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

_MONEY = frozenset({ActionName.ISSUE_REFUND, ActionName.ISSUE_STORE_CREDIT})
_REFUND = frozenset({ActionName.ISSUE_REFUND})

_SPECS: tuple[FactSpec, ...] = (
    FactSpec(
        "session.identity_verified",
        FactType.BOOL,
        "Customer identity verified by the server-side verification flow",
        lambda ctx: ctx.session.identity_verified,
    ),
    FactSpec(
        "session.has_customer",
        FactType.BOOL,
        "Session is linked to a known customer",
        lambda ctx: ctx.session.customer_id is not None,
    ),
    FactSpec("intent.has_order", FactType.BOOL, "Intent references an order", _has_order),
    FactSpec(
        "intent.amount_cents", FactType.INT, "Requested amount in cents", _intent_amount, _MONEY
    ),
    FactSpec(
        "intent.items_in_order",
        FactType.BOOL,
        "Every SKU named in the refund belongs to the order",
        _items_in_order,
        _REFUND,
    ),
    FactSpec(
        "intent.includes_final_sale",
        FactType.BOOL,
        "Refund targets at least one final-sale item",
        _includes_final_sale,
        _REFUND,
    ),
    FactSpec(
        "intent.includes_gift_card",
        FactType.BOOL,
        "Refund targets at least one gift card",
        _includes_gift_card,
        _REFUND,
    ),
    FactSpec(
        "intent.targets_session_customer",
        FactType.BOOL,
        "Store credit is addressed to the session's own customer account",
        _targets_session_customer,
        frozenset({ActionName.ISSUE_STORE_CREDIT}),
    ),
    FactSpec(
        "intent.address_country_changed",
        FactType.BOOL,
        "New shipping address is in a different country than the current one",
        _address_country_changed,
        frozenset({ActionName.UPDATE_ADDRESS}),
    ),
    FactSpec(
        "intent.follow_up_hours_ahead",
        FactType.INT,
        "Whole hours between now and the requested follow-up time",
        _follow_up_hours_ahead,
        frozenset({ActionName.SCHEDULE_FOLLOW_UP}),
    ),
    FactSpec(
        "order.exists", FactType.BOOL, "Referenced order exists", _order_exists, ORDER_ACTIONS
    ),
    FactSpec(
        "order.status",
        FactType.STR,
        "Current order status",
        _order_status,
        ORDER_ACTIONS,
        frozenset(s.value for s in OrderStatus),
    ),
    FactSpec(
        "order.owned_by_session_customer",
        FactType.BOOL,
        "Order belongs to the session's customer",
        _order_owned,
        ORDER_ACTIONS,
    ),
    FactSpec(
        "order.days_since_delivery",
        FactType.INT,
        "Whole days since delivery (missing if not delivered)",
        _days_since_delivery,
        ORDER_ACTIONS,
    ),
    FactSpec(
        "order.amount_refundable_cents",
        FactType.INT,
        "Amount paid minus amount already refunded",
        _amount_refundable,
        ORDER_ACTIONS,
    ),
    FactSpec(
        "order.refunded_after_intent_cents",
        FactType.INT,
        "Everything refunded on the order so far, including this request",
        _refunded_after_intent,
        _REFUND,
    ),
    FactSpec(
        "intent.max_refundable_cents",
        FactType.INT,
        "Most this request may refund, given its items and earlier refunds",
        _max_refundable,
        _REFUND,
    ),
    FactSpec(
        "order.matching_refund_exists",
        FactType.BOOL,
        "The order already has a refund of the same amount for the same items",
        _matching_refund_exists,
        _REFUND,
    ),
    FactSpec(
        "order.is_shipped",
        FactType.BOOL,
        "Order has left the warehouse",
        _order_shipped,
        ORDER_ACTIONS,
    ),
    FactSpec(
        "customer.tier",
        FactType.STR,
        "Loyalty tier of the session customer",
        _customer_tier,
        None,
        frozenset({"standard", "plus", "vip"}),
    ),
    FactSpec(
        "customer.store_credit_30d_cents",
        FactType.INT,
        "Store credit issued to the session customer in the last 30 days",
        _store_credit_30d,
    ),
    FactSpec(
        "customer.store_credit_30d_after_intent_cents",
        FactType.INT,
        "Store credit in the last 30 days including this request",
        _store_credit_after_intent,
        frozenset({ActionName.ISSUE_STORE_CREDIT}),
    ),
)

FACTS: Mapping[str, FactSpec] = {spec.name: spec for spec in _SPECS}
