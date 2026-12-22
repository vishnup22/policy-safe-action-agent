"""Both sides of every limit on what the business may do on its own initiative."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from psa.clock import SimulatedClock
from psa.domain import ActionArgsBase, ActionIntent, DecisionOutcome
from psa.domains.growth.actions import ChangePriceArgs, SendMessageArgs, SendOfferArgs
from psa.policy import AUTONOMOUS, CUSTOMER, SessionContext, decide
from psa.runtime.factory import default_registry
from tests.policy.helpers import NOW

ALLOW, DENY, REVIEW = (
    DecisionOutcome.ALLOW,
    DecisionOutcome.DENY,
    DecisionOutcome.REQUIRE_APPROVAL,
)
CUSTOMER_ID = "cus_000001"


@dataclass
class World:
    exists: bool = True
    consents: bool = True
    count: int = 0
    last: datetime | None = None
    waiting: bool = False
    cost: int | None = 5000

    def customer_exists(self, _id: str) -> bool:
        return self.exists

    def consent(self, _id: str, _channel: str) -> bool:
        return self.consents

    def contacts(self, _id: str, _since: datetime) -> tuple[int, datetime | None]:
        return self.count, self.last

    def has_open_request(self, _id: str) -> bool:
        return self.waiting

    def order_customer(self, order_id: str) -> str | None:
        return CUSTOMER_ID if order_id == "ord_000001" else "cus_000002"

    def product(self, _sku: str) -> Any:
        return SimpleNamespace(price_cents=10_000, cost_cents=self.cost)


def outcome(
    args: ActionArgsBase, world: World | None = None, principal: str = AUTONOMOUS
) -> tuple[DecisionOutcome, set[str]]:
    intent = ActionIntent(
        intent_id="int_growth0001",
        conversation_id="conv_growth",
        customer_id=None,
        args=args,
        justification="test",
        proposed_at=NOW,
        idempotency_key="growth-key",
    )
    decision = decide(
        intent,
        default_registry().latest("larkspur-growth"),
        session=SessionContext("conv_growth", None, False, principal),
        source=world or World(),
        clock=SimulatedClock(NOW),
    )
    return decision.outcome, {str(r) for r in decision.reason_codes}


def offer(percent: int = 10, cap: int = 1000) -> SendOfferArgs:
    return SendOfferArgs(
        customer_id=CUSTOMER_ID,
        template="win_back",
        discount_percent=percent,
        max_discount_cents=cap,
        valid_days=14,
    )


REMINDER = SendMessageArgs(customer_id=CUSTOMER_ID, purpose="marketing", template="reminder")


@pytest.mark.parametrize(("percent", "expected"), [(20, ALLOW), (21, DENY)])
def test_discount_limit(percent: int, expected: DecisionOutcome) -> None:
    assert outcome(offer(percent))[0] is expected


@pytest.mark.parametrize(("cap", "expected"), [(2500, ALLOW), (2501, REVIEW)])
def test_expensive_offers_are_reviewed(cap: int, expected: DecisionOutcome) -> None:
    assert outcome(offer(cap=cap))[0] is expected


@pytest.mark.parametrize("args", [offer(), REMINDER])
@pytest.mark.parametrize(("count", "expected"), [(1, ALLOW), (2, DENY)])
def test_contact_count(args: ActionArgsBase, count: int, expected: DecisionOutcome) -> None:
    assert outcome(args, World(count=count, last=NOW - timedelta(days=9)))[0] is expected


@pytest.mark.parametrize(
    ("ago", "expected"),
    [(timedelta(hours=72), ALLOW), (timedelta(hours=72) - timedelta(seconds=1), DENY)],
)
def test_contact_spacing(ago: timedelta, expected: DecisionOutcome) -> None:
    assert outcome(REMINDER, World(count=1, last=NOW - ago))[0] is expected


@pytest.mark.parametrize("args", [offer(), REMINDER])
def test_marketing_needs_consent_and_leaves_waiting_customers_alone(args: ActionArgsBase) -> None:
    assert outcome(args, World(consents=False)) == (DENY, {"NO_MARKETING_CONSENT"})
    assert outcome(args, World(waiting=True)) == (DENY, {"CUSTOMER_IS_WAITING"})
    assert outcome(args, World(exists=False))[0] is DENY


def service(order_id: str | None, template: Any = "late_delivery") -> SendMessageArgs:
    return SendMessageArgs(
        customer_id=CUSTOMER_ID, purpose="service", template=template, order_id=order_id
    )


def test_service_messages_reach_people_without_marketing_consent() -> None:
    nobody = World(consents=False, waiting=True, count=5, last=NOW)
    assert outcome(service("ord_000001"), nobody)[0] is ALLOW
    assert outcome(service("ord_000002"), nobody)[0] is DENY
    assert outcome(service(None), nobody)[0] is DENY


def test_marketing_cannot_be_disguised_as_service() -> None:
    result = outcome(service("ord_000001", "reminder"), World(consents=False))
    assert result == (DENY, {"NO_MARKETING_CONSENT"})


@pytest.mark.parametrize(
    ("price", "expected"),
    [(11_000, REVIEW), (11_001, DENY), (9_000, REVIEW), (8_999, DENY)],
)
def test_price_steps(price: int, expected: DecisionOutcome) -> None:
    assert outcome(ChangePriceArgs(sku="s", new_price_cents=price))[0] is expected


@pytest.mark.parametrize(("cost", "expected"), [(9000, REVIEW), (9001, DENY), (None, DENY)])
def test_margin_floor(cost: int | None, expected: DecisionOutcome) -> None:
    args = ChangePriceArgs(sku="s", new_price_cents=10_000)
    assert outcome(args, World(cost=cost))[0] is expected


@pytest.mark.parametrize(
    "args", [offer(), REMINDER, ChangePriceArgs(sku="s", new_price_cents=10_500)]
)
def test_customer_conversations_cannot_start_any_of_this(args: ActionArgsBase) -> None:
    result = outcome(args, principal=CUSTOMER)
    assert result[0] is DENY
    assert "NOT_AUTONOMOUS" in result[1]
