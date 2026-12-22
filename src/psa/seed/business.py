"""Synthetic product costs and marketing consent, so business workflows have data to work on."""

from __future__ import annotations

from datetime import datetime
from random import Random

from sqlalchemy.orm import Session

from psa.seed import World
from psa.store.platform import ConsentRow, ProductRow


def load_business_data(world: World, session: Session, *, seed: int, now: datetime) -> None:
    rng = Random(f"business-{seed}")  # noqa: S311 - reproducible synthetic data
    for item in world.catalog:
        # A third of products earn too little, which is what the profitability workflow finds.
        share = rng.uniform(0.72, 0.85) if rng.random() < 1 / 3 else rng.uniform(0.35, 0.65)
        session.add(
            ProductRow(
                product_id=f"prd_{item.sku.lower()}",
                sku=item.sku,
                name=item.name,
                category=item.category.value,
                price_cents=item.unit_price_cents,
                cost_cents=int(item.unit_price_cents * share),
                stock=rng.randrange(0, 200),
                updated_at=now,
            )
        )
    for customer in world.customers:
        session.add(
            ConsentRow(
                customer_id=customer.customer_id,
                channel="email",
                granted=rng.random() < 0.7,
                source="synthetic",
                updated_at=now,
            )
        )
    session.flush()
