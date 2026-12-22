"""Business figures computed from the system of record. They describe; they don't show cause."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from psa.domain import OrderStatus
from psa.store.models import OrderItemRow, OrderRow
from psa.store.platform import ProductRow

LATE_AFTER = timedelta(days=7)


@dataclass(frozen=True)
class Kpi:
    key: str
    label: str
    unit: str
    """cents | share | count"""
    better: str
    """up | down"""
    value: float | None
    """None when there is nothing to divide by."""
    previous: float | None


def kpis(db: Session, now: datetime, *, days: int = 30) -> list[Kpi]:
    """Each figure for the last `days`, and for the same length of time before that."""
    window = timedelta(days=days)
    current, before = _figures(db, now - window, now), _figures(db, now - 2 * window, now - window)
    return [
        Kpi(key, label, unit, better, current[key], before[key])
        for key, label, unit, better in (
            ("net_revenue", "Net revenue", "cents", "up"),
            ("orders", "Orders", "count", "up"),
            ("gross_margin", "Gross margin", "share", "up"),
            ("repeat_purchase_rate", "Orders from returning customers", "share", "up"),
            ("refund_rate", "Revenue refunded", "share", "down"),
            ("late_delivery_rate", "Deliveries over 7 days", "share", "down"),
        )
    ]


def _ratio(part: float, whole: float) -> float | None:
    return round(part / whole, 4) if whole else None


def _figures(db: Session, start: datetime, end: datetime) -> dict[str, float | None]:
    placed = (
        OrderRow.placed_at > start,
        OrderRow.placed_at <= end,
        OrderRow.status != OrderStatus.CANCELLED,
    )
    earlier = OrderRow.__table__.alias("earlier")
    returning = (
        select(earlier.c.order_id)
        .where(
            earlier.c.customer_id == OrderRow.customer_id,
            earlier.c.placed_at < OrderRow.placed_at,
            earlier.c.status != OrderStatus.CANCELLED,
        )
        .exists()
    )
    count, paid, refunded, repeat = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(OrderRow.amount_paid_cents), 0),
            func.coalesce(func.sum(OrderRow.amount_refunded_cents), 0),
            func.count().filter(returning),
        ).where(*placed)
    ).one()
    line = OrderItemRow.quantity * OrderItemRow.unit_price_cents
    goods = OrderItemRow.quantity * ProductRow.cost_cents
    # Only lines whose cost is known, so a missing cost never looks like profit.
    sold, cost = db.execute(
        select(func.coalesce(func.sum(line), 0), func.coalesce(func.sum(goods), 0))
        .join(OrderRow, OrderRow.order_id == OrderItemRow.order_id)
        .join(ProductRow, ProductRow.sku == OrderItemRow.sku)
        .where(*placed, ProductRow.cost_cents.is_not(None))
    ).one()
    late = case((OrderRow.delivered_at - OrderRow.shipped_at > LATE_AFTER, 1), else_=0)
    delivered, late_count = db.execute(
        select(func.count(), func.coalesce(func.sum(late), 0)).where(
            OrderRow.delivered_at > start,
            OrderRow.delivered_at <= end,
            OrderRow.shipped_at.is_not(None),
        )
    ).one()
    return {
        "net_revenue": float(paid - refunded),
        "orders": float(count),
        "gross_margin": _ratio(float(sold - cost), float(sold)),
        "repeat_purchase_rate": _ratio(repeat, count),
        "refund_rate": _ratio(float(refunded), float(paid)),
        "late_delivery_rate": _ratio(float(late_count), delivered),
    }
