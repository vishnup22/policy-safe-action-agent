"""Where the business can improve: who or what to act on, and the options for each."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from psa.core.workflow import Option, Subject, Workflow
from psa.domain import OrderStatus
from psa.domains.growth.actions import ChangePriceArgs, SendMessageArgs, SendOfferArgs
from psa.store.models import CustomerRow, OrderRow
from psa.store.platform import ConsentRow, ProductRow

BOUGHT = (OrderStatus.DELIVERED, OrderStatus.PARTIALLY_REFUNDED)
CUSTOMER_FEATURES = ("orders", "average_order", "days_since_order", "loyalty")
LOW_MARGIN_BPS = 3000
TIER_LEVEL = {"standard": 0.0, "plus": 0.5, "vip": 1.0}


def _offers(customer_id: str, template: str, average_cents: int) -> tuple[Option, ...]:
    def offer(percent: int) -> Option:
        cap = max(100, min(2500, average_cents * percent // 100))
        return Option(
            f"offer_{percent}",
            f"{percent}% off the next order, up to ${cap / 100:.2f}",
            SendOfferArgs.model_validate(
                {
                    "customer_id": customer_id,
                    "template": template,
                    "discount_percent": percent,
                    "max_discount_cents": cap,
                    "valid_days": 14,
                }
            ),
            cost_cents=cap,
        )

    reminder = Option(
        "reminder",
        "A reminder without a discount",
        SendMessageArgs(customer_id=customer_id, purpose="marketing", template="reminder"),
    )
    return reminder, offer(5), offer(10), offer(15)


def _customers(
    db: Session, now: datetime, limit: int, *, template: str, oldest: int, newest: int
) -> list[Subject]:
    """Consenting customers whose last purchase was between `newest` and `oldest` days ago."""
    last = func.max(OrderRow.placed_at)
    rows = db.execute(
        select(
            CustomerRow.customer_id,
            CustomerRow.tier,
            func.count(OrderRow.order_id),
            func.avg(OrderRow.amount_paid_cents - OrderRow.amount_refunded_cents),
            last,
        )
        .join(OrderRow, OrderRow.customer_id == CustomerRow.customer_id)
        .where(
            OrderRow.status.in_(BOUGHT),
            exists().where(
                ConsentRow.customer_id == CustomerRow.customer_id,
                ConsentRow.channel == "email",
                ConsentRow.granted,
            ),
        )
        .group_by(CustomerRow.customer_id, CustomerRow.tier)
        .having(last <= now - timedelta(days=newest), last > now - timedelta(days=oldest))
        .order_by(last.desc(), CustomerRow.customer_id)
        .limit(limit)
    ).all()
    return [
        Subject(
            key=f"{customer_id}:{now:%Y-%m}",
            customer_id=customer_id,
            options=_offers(customer_id, template, int(average)),
            context={
                "orders": min(int(orders), 10) / 10,
                "average_order": min(int(average), 50_000) / 50_000,
                "days_since_order": min((now - latest).days, 180) / 180,
                "loyalty": TIER_LEVEL[tier.value],
            },
        )
        for customer_id, tier, orders, average, latest in rows
    ]


def _win_back(db: Session, now: datetime, limit: int) -> Sequence[Subject]:
    return _customers(db, now, limit, template="win_back", oldest=180, newest=45)


def _repeat(db: Session, now: datetime, limit: int) -> Sequence[Subject]:
    return _customers(db, now, limit, template="repeat", oldest=45, newest=10)


def _margins(db: Session, now: datetime, limit: int) -> Sequence[Subject]:
    margin = (ProductRow.price_cents - ProductRow.cost_cents) * 10_000 / ProductRow.price_cents
    rows = db.scalars(
        select(ProductRow)
        .where(ProductRow.cost_cents.is_not(None), ProductRow.price_cents > 0)
        .where(margin < LOW_MARGIN_BPS)
        .order_by(margin, ProductRow.sku)
        .limit(limit)
    )

    def raised(product: ProductRow, percent: int) -> Option:
        price = product.price_cents * (100 + percent) // 100
        return Option(
            f"raise_{percent}",
            f"Raise the price by {percent}% to ${price / 100:.2f}",
            ChangePriceArgs(sku=product.sku, new_price_cents=price),
        )

    subjects: list[Subject] = []
    for product in rows:
        assert product.cost_cents is not None
        subjects.append(
            Subject(
                key=f"{product.sku}:{now:%Y-%m}",
                options=(raised(product, 5), raised(product, 10)),
                context={
                    "margin": (product.price_cents - product.cost_cents) / product.price_cents,
                    "price": min(product.price_cents, 50_000) / 50_000,
                },
            )
        )
    return subjects


def _late(db: Session, now: datetime, limit: int) -> Sequence[Subject]:
    orders = db.scalars(
        select(OrderRow)
        .where(
            OrderRow.status == OrderStatus.SHIPPED,
            OrderRow.delivered_at.is_(None),
            OrderRow.shipped_at <= now - timedelta(days=7),
        )
        .order_by(OrderRow.shipped_at, OrderRow.order_id)
        .limit(limit)
    )
    subjects: list[Subject] = []
    for order in orders:
        assert order.shipped_at is not None
        notice = SendMessageArgs(
            customer_id=order.customer_id,
            purpose="service",
            template="late_delivery",
            order_id=order.order_id,
        )
        subjects.append(
            Subject(
                key=order.order_id,
                customer_id=order.customer_id,
                options=(Option("notify", "Tell the customer their order is late", notice),),
                context={"days_in_transit": min((now - order.shipped_at).days, 90) / 90},
            )
        )
    return subjects


WORKFLOWS = {
    w.name: w
    for w in (
        Workflow(
            "retention",
            "Bring back customers who haven't ordered for 45 to 180 days",
            "repeat_purchase_rate",
            CUSTOMER_FEATURES,
            _win_back,
            ("offer_10", "offer_5", "reminder"),
        ),
        Workflow(
            "revenue",
            "Suggest another purchase to recent customers",
            "margin_per_subject",
            CUSTOMER_FEATURES,
            _repeat,
            ("reminder", "offer_5"),
        ),
        Workflow(
            "profitability",
            "Raise prices of products that earn too little",
            "gross_margin",
            ("margin", "price"),
            _margins,
            ("raise_5",),
        ),
        Workflow(
            "operations",
            "Tell customers about late deliveries before they have to ask",
            "late_delivery_rate",
            ("days_in_transit",),
            _late,
            ("notify",),
        ),
    )
}
