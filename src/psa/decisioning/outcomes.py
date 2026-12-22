"""The outcome ledger: what customers did after an assignment, and whether it made a difference.

Every assignment gets exactly one closing entry once its window has passed, including "nothing
happened". Results compare all treated subjects with the holdout, whether or not the action
went through, so failed sends can't flatter the numbers.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from math import sqrt
from statistics import fmean, variance

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from psa.clock import Clock
from psa.decisioning.learning import ATTRIBUTION_WINDOW
from psa.domain import OrderStatus
from psa.store import new_id
from psa.store.models import OrderItemRow, OrderRow
from psa.store.platform import OfferRow, OfferStatus, OutcomeRow, ProductRow, TreatmentRow

MIN_GROUP = 100
"""Fewer subjects than this in either group and no effect is claimed."""
Z95 = 1.96


def record_outcome(
    db: Session,
    clock: Clock,
    treatment_id: str,
    *,
    kind: str,
    source_key: str,
    revenue_cents: int = 0,
    cost_cents: int = 0,
    simulated: bool,
) -> str | None:
    """Add one ledger entry. Recording the same source twice changes nothing."""
    already = db.scalar(
        select(OutcomeRow.outcome_id).where(
            OutcomeRow.treatment_id == treatment_id, OutcomeRow.source_key == source_key
        )
    )
    if already is not None:
        return None
    row = OutcomeRow(
        outcome_id=new_id("out"),
        treatment_id=treatment_id,
        kind=kind,
        revenue_cents=revenue_cents,
        cost_cents=cost_cents,
        simulated=simulated,
        source_key=source_key,
        at=clock.now(),
    )
    db.add(row)
    db.flush()
    return row.outcome_id


def attribute_orders(db: Session, clock: Clock, *, simulated: bool) -> int:
    """Close assignments whose window has passed, using the customer's own orders in it."""
    now = clock.now()
    open_treatments = db.scalars(
        select(TreatmentRow)
        .where(
            TreatmentRow.customer_id.is_not(None),
            TreatmentRow.assigned_at <= now - ATTRIBUTION_WINDOW,
            ~exists().where(OutcomeRow.treatment_id == TreatmentRow.treatment_id),
        )
        .order_by(TreatmentRow.assigned_at)
        .with_for_update(skip_locked=True)
    ).all()
    for treatment in open_treatments:
        revenue, cost = _purchases(db, treatment)
        record_outcome(
            db,
            clock,
            treatment.treatment_id,
            kind="purchase" if revenue else "no_purchase",
            source_key="window",
            revenue_cents=revenue,
            cost_cents=cost,
            simulated=simulated,
        )
    return len(open_treatments)


def _purchases(db: Session, treatment: TreatmentRow) -> tuple[int, int]:
    """(revenue kept, cost of goods) for orders in the window. Unknown costs count as revenue."""
    orders = db.scalars(
        select(OrderRow).where(
            OrderRow.customer_id == treatment.customer_id,
            OrderRow.placed_at > treatment.assigned_at,
            OrderRow.placed_at <= treatment.assigned_at + ATTRIBUTION_WINDOW,
            OrderRow.status != OrderStatus.CANCELLED,
        )
    ).all()
    revenue = sum(o.amount_paid_cents - o.amount_refunded_cents for o in orders)
    cost = 0
    for item, unit_cost, price in db.execute(
        select(OrderItemRow, ProductRow.cost_cents, OrderItemRow.unit_price_cents)
        .outerjoin(ProductRow, ProductRow.sku == OrderItemRow.sku)
        .where(OrderItemRow.order_id.in_([o.order_id for o in orders]))
    ):
        # An unknown cost must not look like profit.
        cost += item.quantity * (unit_cost if unit_cost is not None else price)
    return revenue, cost


def expire_offers(db: Session, clock: Clock) -> int:
    offers = db.scalars(
        select(OfferRow)
        .where(OfferRow.status == OfferStatus.SENT, OfferRow.expires_at <= clock.now())
        .with_for_update(skip_locked=True)
    ).all()
    for offer in offers:
        offer.status = OfferStatus.EXPIRED
    return len(offers)


@dataclass(frozen=True)
class GroupResult:
    subjects: int
    conversion_rate: float
    margin_per_subject_cents: float


@dataclass(frozen=True)
class ObjectiveResult:
    """Effect of the objective, measured against the subjects that got nothing."""

    treated: GroupResult
    holdout: GroupResult
    lift_cents: float | None
    lift_low_cents: float | None
    lift_high_cents: float | None
    verdict: str
    """not_enough_data | no_clear_effect | better | worse"""
    simulated: bool


def objective_result(db: Session, objective_id: str) -> ObjectiveResult:
    margins: dict[bool, list[float]] = {True: [], False: []}
    simulated = False
    totals: dict[str, tuple[bool, float]] = {}
    for treatment_id, holdout, revenue, cost, sim in db.execute(
        select(
            TreatmentRow.treatment_id,
            TreatmentRow.holdout,
            OutcomeRow.revenue_cents,
            OutcomeRow.cost_cents,
            OutcomeRow.simulated,
        )
        .join(OutcomeRow, OutcomeRow.treatment_id == TreatmentRow.treatment_id)
        .where(TreatmentRow.objective_id == objective_id)
    ):
        _, before = totals.get(treatment_id, (holdout, 0.0))
        totals[treatment_id] = (holdout, before + revenue - cost)
        simulated = simulated or sim
    for holdout, margin in totals.values():
        margins[holdout].append(margin)
    return compare(margins[False], margins[True], simulated=simulated)


def compare(
    treated: Sequence[float], holdout: Sequence[float], *, simulated: bool
) -> ObjectiveResult:
    groups = (_group(treated), _group(holdout))
    if min(len(treated), len(holdout)) < MIN_GROUP:
        return ObjectiveResult(*groups, None, None, None, "not_enough_data", simulated)
    lift = fmean(treated) - fmean(holdout)
    spread = Z95 * sqrt(variance(treated) / len(treated) + variance(holdout) / len(holdout))
    low, high = lift - spread, lift + spread
    verdict = "better" if low > 0 else "worse" if high < 0 else "no_clear_effect"
    return ObjectiveResult(*groups, lift, low, high, verdict, simulated)


def _group(margins: Sequence[float]) -> GroupResult:
    if not margins:
        return GroupResult(0, 0.0, 0.0)
    return GroupResult(
        len(margins), sum(m > 0 for m in margins) / len(margins), round(fmean(margins), 2)
    )
