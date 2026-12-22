"""Rankers stay inside the allowed options; outcomes are counted once and claimed carefully."""

from __future__ import annotations

from datetime import timedelta
from random import Random

import pytest
from evals.business import RANKER_NAMES, ranker_named, simulate
from sqlalchemy import func, select

from psa.decisioning.kpis import kpis
from psa.decisioning.learning import build_ranker, observations
from psa.decisioning.outcomes import (
    MIN_GROUP,
    attribute_orders,
    compare,
    expire_offers,
    objective_result,
    record_outcome,
)
from psa.decisioning.rankers import Observation
from psa.domain import OrderStatus
from psa.domains.growth.workflows import WORKFLOWS
from psa.store.models import OrderItemRow, OrderRow
from psa.store.platform import OfferRow, OfferStatus, OutcomeRow, ProductRow
from tests.autonomy.helpers import Business, fresh_business
from tests.policy.helpers import NOW
from tests.store.conftest import SchemaFactory

CONTEXT = {"orders": 0.2, "average_order": 0.3, "days_since_order": 0.5, "loyalty": 0.0}


@pytest.mark.parametrize("name", RANKER_NAMES)
def test_rankers_only_choose_what_is_offered(name: str) -> None:
    rng = Random(1)
    ranker = ranker_named(name, rng)
    everything = ["none", "reminder", "offer_5", "offer_10", "offer_15"]
    for _ in range(500):
        allowed = ["none", *(o for o in everything[1:] if rng.random() < 0.5)]
        choice = ranker.choose(CONTEXT, allowed)
        assert choice.option in allowed
        assert 0 < choice.propensity <= 1
        # Something no longer allowed must not come back because it once paid well.
        ranker.learn(Observation(CONTEXT, "offer_15", 1000.0))


def test_the_simulation_is_reproducible() -> None:
    first = simulate("contextual", 3, 200, "discounts_help")
    assert first == simulate("contextual", 3, 200, "discounts_help")


def test_learning_beats_wrong_rules_in_simulation() -> None:
    def margin(name: str) -> float:
        runs = [simulate(name, seed, 1000, "discounts_dont_help") for seed in range(5)]
        return sum(r["margin"] for r in runs) / 5

    assert margin("contextual") > margin("rules")


def test_no_effect_is_claimed_from_small_groups() -> None:
    few = [100.0] * (MIN_GROUP - 1)
    result = compare(few, [0.0] * 500, simulated=True)
    assert (result.verdict, result.lift_cents) == ("not_enough_data", None)


@pytest.mark.parametrize(
    ("shift", "verdict"), [(100.0, "better"), (-100.0, "worse"), (0.0, "no_clear_effect")]
)
def test_verdicts_follow_the_interval(shift: float, verdict: str) -> None:
    rng = Random(4)
    holdout = [rng.gauss(500, 50) for _ in range(300)]
    treated = [rng.gauss(500, 50) + shift for _ in range(300)]
    result = compare(treated, holdout, simulated=True)
    assert result.verdict == verdict
    assert result.lift_low_cents is not None
    assert result.lift_high_cents is not None
    assert result.lift_low_cents < shift + 15
    assert result.lift_high_cents > shift - 15


# ------------------------------------------------------------------ ledger


@pytest.fixture
def business(schemas: SchemaFactory) -> Business:
    return fresh_business(schemas)


def _buy(business: Business, customer_id: str, order_id: str) -> None:
    with business.sessions.begin() as db:
        product = db.scalars(select(ProductRow).order_by(ProductRow.sku)).first()
        example = db.scalars(select(OrderRow)).first()
        assert product is not None
        assert example is not None
        db.add(
            OrderRow(
                order_id=order_id,
                customer_id=customer_id,
                status=OrderStatus.PAID,
                amount_paid_cents=product.price_cents,
                amount_refunded_cents=0,
                shipping_address=example.shipping_address,
                placed_at=NOW + timedelta(days=3),
            )
        )
        db.flush()
        db.add(
            OrderItemRow(
                order_id=order_id,
                position=0,
                sku=product.sku,
                name=product.name,
                category=example.items[0].category,
                quantity=1,
                unit_price_cents=product.price_cents,
            )
        )


def test_every_assignment_gets_one_closing_entry(business: Business) -> None:
    objective = business.objective("retention", holdout_rate=0.3)
    business.runner.run(objective, requested_by="test")
    rows = business.treatments(objective)
    buyer = next(r for r in rows if r.idempotency_key)
    assert buyer.customer_id is not None
    _buy(business, buyer.customer_id, "ord_bought1")

    def close() -> int:
        with business.sessions.begin() as db:
            return attribute_orders(db, business.clock, simulated=True)

    business.clock.advance(timedelta(days=30) - timedelta(seconds=1))
    assert close() == 0
    business.clock.advance(timedelta(seconds=1))
    assert (close(), close()) == (len(rows), 0)
    with business.sessions() as db:
        entry = db.scalars(
            select(OutcomeRow).where(OutcomeRow.treatment_id == buyer.treatment_id)
        ).one()
        seen = observations(db, objective, WORKFLOWS["retention"])
        result = objective_result(db, objective)
    assert entry.kind == "purchase"
    assert 0 < entry.cost_cents < entry.revenue_cents
    assert len(seen) == len(rows)
    assert result.verdict == "not_enough_data"
    assert result.simulated
    ranker = build_ranker(
        "contextual", WORKFLOWS["retention"], business.sessions, objective, Random(1)
    )
    assert ranker.choose(rows[0].context, ["none"]).option == "none"


def test_recording_the_same_source_twice_changes_nothing(business: Business) -> None:
    objective = business.objective("retention")
    business.runner.run(objective, requested_by="test")
    treatment = business.treatments(objective)[0].treatment_id
    with business.sessions.begin() as db:
        ids = [
            record_outcome(
                db,
                business.clock,
                treatment,
                kind="purchase",
                source_key="order-1",
                revenue_cents=100,
                simulated=True,
            )
            for _ in range(2)
        ]
        assert db.scalar(select(func.count()).select_from(OutcomeRow)) == 1
    assert ids[1] is None


def test_offers_expire(business: Business) -> None:
    business.runner.run(business.objective("retention"), requested_by="test")
    business.clock.advance(timedelta(days=14))
    with business.sessions.begin() as db:
        assert expire_offers(db, business.clock) == len(business.messages.sent)
    with business.sessions() as db:
        assert set(db.scalars(select(OfferRow.status))) == {OfferStatus.EXPIRED}


def test_kpis_cover_two_periods(business: Business) -> None:
    with business.sessions() as db:
        found = {k.key: k for k in kpis(db, NOW)}
        nothing = kpis(db, NOW - timedelta(days=5000))
    assert found["orders"].value
    for key in ("gross_margin", "repeat_purchase_rate", "refund_rate", "late_delivery_rate"):
        value = found[key].value
        assert value is not None
        assert 0 <= value <= 1
    assert {k.value for k in nothing} == {0.0, None}
