"""Shopify against a fake development store. Nothing here has touched the real API."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from psa.clock import SimulatedClock
from psa.domain import ActionIntent, Address, OrderStatus
from psa.executor import ActionService, ExecutionStatus, Executor, Reconciler, Submission
from psa.executor.executor import TAKEOVER_AFTER
from psa.integrations.external import External, connect
from psa.integrations.shopify.client import (
    Credentials,
    ShopifyConfigError,
    credentials_from_env,
)
from psa.integrations.shopify.mapping import UnsupportedRecordError, cents, map_order
from psa.integrations.shopify.sync import ShopifySync
from psa.integrations.shopify.webhooks import BadSignatureError, WebhookProcessor, receive
from psa.runtime.factory import default_registry
from psa.store import EventLog, tenant_sessions
from psa.store.models import ConversationRow, CustomerRow, OrderRow, RefundRow
from psa.store.platform import (
    ConnectionMode,
    ConnectionRow,
    ConsentRow,
    DeliveryStatus,
    ProductRow,
    WebhookDeliveryRow,
)
from psa.tools import SimulatedStripe
from psa.tools.context import Workspace
from psa.tools.messages import SimulatedMessages
from tests.autonomy.helpers import add_tenant
from tests.integrations.fake_shop import FakeShop, signed
from tests.policy.helpers import NOW

pytestmark = pytest.mark.db


@dataclass
class Store:
    admin: sessionmaker[Session]
    mode: ConnectionMode = ConnectionMode.LIVE
    shop: FakeShop = field(default_factory=FakeShop)
    clock: SimulatedClock = field(default_factory=lambda: SimulatedClock(NOW))

    def __post_init__(self) -> None:
        self.sessions = tenant_sessions(self.admin, add_tenant(self.admin))
        self.external = External(SimulatedStripe(), SimulatedMessages(), self.shop.clients())
        with self.sessions.begin() as db:
            known = self.external.shopify.credentials
            self.connection = connect(
                db, self.clock, self.shop.domain, mode=self.mode, credentials=known
            )
        self.sync: ShopifySync = self.external.sync(self.sessions, self.clock, self.connection)
        self.executor = Executor(self.clock, gateways=self.external.gateways())
        self.service = ActionService(self.executor, refresh=self.external.refresh)

    def order(self, number: int = 1, **values: Any) -> tuple[str, str]:
        gid = self.shop.add_order(number, **values)
        order_id = self.sync.order(gid)
        assert order_id is not None
        return gid, order_id

    def act(self, order_id: str, action: str, key: str = "k1", **args: Any) -> Submission:
        with self.sessions.begin() as db:
            customer_id = db.get_one(OrderRow, order_id).customer_id
            conversation = EventLog(db).start_conversation(at=NOW, customer_id=customer_id)
            db.get_one(ConversationRow, conversation).identity_verified = True
        policy = default_registry().latest("larkspur-returns")
        ws = Workspace(self.sessions, self.clock, conversation, policy)
        unique = hashlib.sha256(f"{self.shop.domain}{key}".encode()).hexdigest()[:16]
        intent = ActionIntent.model_validate(
            {
                "intent_id": f"int_{unique}",
                "conversation_id": conversation,
                "customer_id": customer_id,
                "args": {"action": action, "order_id": order_id, **args},
                "justification": "test",
                "proposed_at": NOW,
                "idempotency_key": f"idem_{unique}",
            }
        )
        return self.service.submit(ws, intent)

    def refund(self, order_id: str, amount: int, key: str = "k1") -> Submission:
        return self.act(
            order_id, "issue_refund", key, amount_cents=amount, item_skus=["SHOP-1"], reason="x"
        )

    def row(self, order_id: str) -> OrderRow:
        with self.sessions() as db:
            return db.get_one(OrderRow, order_id)

    def set_mode(self, mode: ConnectionMode) -> None:
        with self.sessions.begin() as db:
            db.get_one(ConnectionRow, self.connection.connection_id).mode = mode

    def deliver(self, topic: str, body: dict[str, Any], webhook_id: str) -> bool:
        return receive(
            self.admin,
            self.clock,
            self.external.shopify.credentials,
            *signed(topic, body, webhook_id, self.shop.domain),
        )

    def process(self) -> list[DeliveryStatus]:
        done = WebhookProcessor(self.sessions, self.clock, self.sync).run_due()
        return [status for _, status in done]


@pytest.fixture
def store(sessions: sessionmaker[Session]) -> Store:
    return Store(sessions)


def error(submission: Submission) -> str | None:
    assert submission.execution is not None
    return submission.execution.error_code


# ------------------------------------------------------------------ sync


def test_an_order_arrives_with_customer_consent_items_and_past_refunds(store: Store) -> None:
    gid = store.shop.add_order(1)
    store.shop.staff_refund(gid, 1000)
    order_id = store.sync.order(gid)
    assert order_id is not None
    with store.sessions() as db:
        order = db.get_one(OrderRow, order_id)
        refund = db.scalars(select(RefundRow).where(RefundRow.order_id == order_id)).one()
        consent = db.get_one(ConsentRow, (order.customer_id, "email"))
    assert order.status is OrderStatus.PARTIALLY_REFUNDED
    assert (order.amount_paid_cents, order.amount_refunded_cents) == (8000, 1000)
    assert (refund.amount_cents, consent.granted, order.items[0].sku) == (1000, True, "SHOP-1")


def test_syncing_twice_changes_nothing(store: Store) -> None:
    gid, order_id = store.order()
    store.shop.staff_refund(gid, 1000)
    assert [store.sync.order(gid) for _ in range(3)] == [order_id] * 3
    with store.sessions() as db:
        assert len(db.scalars(select(RefundRow).where(RefundRow.order_id == order_id)).all()) == 1


def test_a_full_pass_covers_every_page_then_only_changes(store: Store) -> None:
    for number in range(1, 46):
        store.shop.add_order(number)
    store.shop.orders["gid://shopify/Order/7"]["currencyCode"] = "EUR"
    assert store.sync.orders() == {"stored": 44, "unsupported": 1, "later": 0}
    store.clock.advance(timedelta(hours=1))
    store.shop.orders["gid://shopify/Order/3"]["updatedAt"] = store.clock.now().isoformat()
    assert store.sync.orders()["stored"] == 1


def test_a_long_pass_continues_where_it_stopped(store: Store) -> None:
    for number in range(1, 46):
        store.shop.add_order(number)
    stored = [store.sync.orders(max_pages=1)["stored"] for _ in range(3)]
    assert stored == [20, 20, 5]


def test_products_bring_their_cost(store: Store) -> None:
    assert store.sync.products() == 1
    with store.sessions() as db:
        product = db.scalars(select(ProductRow).where(ProductRow.sku == "SHOP-1")).one()
    assert (product.price_cents, product.cost_cents) == (8000, 6150)


def test_an_opt_out_here_survives_an_older_answer_from_shopify(store: Store) -> None:
    gid, order_id = store.order()
    customer = store.row(order_id).customer_id
    with store.sessions.begin() as db:
        row = db.get_one(ConsentRow, (customer, "email"))
        row.granted, row.source, row.updated_at = False, "customer", NOW
    store.sync.order(gid)
    with store.sessions() as db:
        assert not db.get_one(ConsentRow, (customer, "email")).granted


@pytest.mark.parametrize(
    "change",
    [
        {"currencyCode": "EUR"},
        {"customer": None},
        {"shippingAddress": None},
        {"lineItems": {"pageInfo": {"hasNextPage": True}, "nodes": []}},
    ],
)
def test_records_we_cannot_model_are_refused(change: dict[str, Any]) -> None:
    shop = FakeShop()
    gid = shop.add_order(1)
    shop.orders[gid].update(change)
    with pytest.raises(UnsupportedRecordError):
        map_order(shop._view(gid))  # pyright: ignore[reportPrivateUsage]


def test_money_is_never_rounded() -> None:
    assert (cents("12.3"), cents("0.01"), cents("80")) == (1230, 1, 8000)
    with pytest.raises(UnsupportedRecordError):
        cents("1.005")


# ------------------------------------------------------------------ writes


def test_a_refund_reaches_shopify_once_and_is_recorded(store: Store) -> None:
    gid, order_id = store.order()
    result = store.refund(order_id, 3000)
    assert result.execution is not None
    assert result.execution.status is ExecutionStatus.EXECUTED
    store.sync.order(gid)
    assert store.shop.refunded(gid) == store.row(order_id).amount_refunded_cents == 3000
    with store.sessions() as db:
        assert len(db.scalars(select(RefundRow).where(RefundRow.order_id == order_id)).all()) == 1


def test_a_lost_answer_is_looked_up_not_repeated(store: Store) -> None:
    gid, order_id = store.order()
    down: list[str] = []

    def lose(operation: str) -> httpx.Response | None:
        if operation == "Refund":
            down.append(operation)  # Shopify did it, then became unreachable
        return httpx.Response(502) if down else None

    store.shop.after = lose
    first = store.refund(order_id, 3000)
    assert first.execution is not None
    assert first.execution.status is ExecutionStatus.PENDING
    store.shop.after = lambda _op: None
    store.clock.advance(TAKEOVER_AFTER * 2)
    reconciler = Reconciler(store.sessions, store.clock, store.executor, default_registry())
    assert [r.status for r in reconciler.run_due()] == [ExecutionStatus.EXECUTED]
    assert store.shop.refunded(gid) == store.row(order_id).amount_refunded_cents == 3000


def test_a_refund_made_in_shopify_counts_before_ours_is_decided(store: Store) -> None:
    """Our copy says $80 is left; Shopify's staff refunded $60 a moment ago."""
    gid, order_id = store.order()
    store.shop.staff_refund(gid, 6000)
    result = store.refund(order_id, 3000)
    assert result.decision is not None
    assert "AMOUNT_EXCEEDS_REFUNDABLE" in {str(r) for r in result.decision.reason_codes}
    assert store.shop.refunded(gid) == 6000


def test_racing_refunds_never_exceed_what_was_paid(store: Store) -> None:
    gid, order_id = store.order()

    def ours(n: int) -> Submission:
        return store.refund(order_id, 3000, key=f"race{n}")

    with ThreadPoolExecutor(6) as pool:
        staff = pool.submit(store.shop.staff_refund, gid, 2000)
        list(pool.map(ours, range(5)))
        staff.result()
    assert store.shop.refunded(gid) <= 8000
    store.sync.order(gid)
    assert store.row(order_id).amount_refunded_cents == store.shop.refunded(gid)


def test_stale_facts_fail_closed(store: Store) -> None:
    gid, order_id = store.order()
    store.clock.advance(timedelta(minutes=3))
    store.shop.before = lambda _op: httpx.Response(503)
    assert error(store.refund(order_id, 3000)) == "stale_facts"
    assert store.shop.refunded(gid) == 0


@pytest.mark.parametrize("mode", [ConnectionMode.READ_ONLY, ConnectionMode.SHADOW])
def test_nothing_is_written_unless_the_connection_is_live(
    store: Store, mode: ConnectionMode
) -> None:
    gid, order_id = store.order()
    store.set_mode(mode)
    result = store.refund(order_id, 3000)
    if mode is ConnectionMode.SHADOW:
        assert result.shadowed
    else:
        assert error(result) == "connection_read_only"
    assert store.shop.refunded(gid) == 0
    assert "Refund" not in store.shop.calls


def test_actions_shopify_would_not_hear_about_are_refused(store: Store) -> None:
    _, order_id = store.order()
    customer = store.row(order_id).customer_id
    with store.sessions.begin() as db:
        conversation = EventLog(db).start_conversation(at=NOW, customer_id=customer)
        db.get_one(ConversationRow, conversation).identity_verified = True
    policy = default_registry().latest("larkspur-returns")
    intent = ActionIntent.model_validate(
        {
            "intent_id": "int_storecredit",
            "conversation_id": conversation,
            "customer_id": customer,
            "args": {
                "action": "issue_store_credit",
                "customer_id": customer,
                "amount_cents": 500,
                "reason": "x",
            },
            "justification": "test",
            "proposed_at": NOW,
            "idempotency_key": "idem_credit",
        }
    )
    ws = Workspace(store.sessions, store.clock, conversation, policy)
    assert error(store.service.submit(ws, intent)) == "not_supported"


def _unshipped(order: dict[str, Any]) -> None:
    order["fulfillments"] = []
    order["displayFulfillmentStatus"] = "UNFULFILLED"
    order["processedAt"] = (NOW - timedelta(minutes=10)).isoformat()


def test_cancelling_and_changing_the_address_reach_shopify(store: Store) -> None:
    changes: list[tuple[str, dict[str, Any]]] = [
        ("cancel_order", {"reason": "changed my mind"}),
        (
            "update_address",
            {
                "new_address": Address(
                    line1="2 New Rd", city="Salem", region="OR", postal_code="97301", country="US"
                ).model_dump()
            },
        ),
    ]
    for number, (action, args) in enumerate(changes, start=1):
        gid = store.shop.add_order(number)
        _unshipped(store.shop.orders[gid])
        order_id = store.sync.order(gid)
        assert order_id is not None
        result = store.act(order_id, action, key=action, **args)
        assert result.execution is not None, result.decision
        assert result.execution.status is ExecutionStatus.EXECUTED, result.execution
    assert store.shop.orders["gid://shopify/Order/1"]["cancelledAt"]
    assert store.shop.orders["gid://shopify/Order/2"]["shippingAddress"]["address1"] == "2 New Rd"


# ------------------------------------------------------------------ webhooks


def test_a_repeated_webhook_causes_one_change(store: Store) -> None:
    store.shop.add_order(1)
    body = {"id": 1}
    assert [store.deliver("orders/create", body, "wh1") for _ in range(3)] == [True, False, False]
    assert store.process() == [DeliveryStatus.PROCESSED]
    assert store.process() == []


def test_concurrent_copies_of_a_webhook_are_stored_once(store: Store) -> None:
    with ThreadPoolExecutor(8) as pool:
        stored = list(
            pool.map(lambda _: store.deliver("orders/create", {"id": 1}, "wh1"), range(8))
        )
    assert stored.count(True) == 1


def test_a_failed_webhook_is_retried_later(store: Store) -> None:
    store.shop.add_order(1)
    store.deliver("orders/updated", {"id": 1}, "wh1")
    store.shop.before = lambda _op: httpx.Response(500)
    assert store.process() == [DeliveryStatus.RECEIVED]
    store.shop.before = lambda _op: None
    assert store.process() == []
    store.clock.advance(timedelta(minutes=5))
    assert store.process() == [DeliveryStatus.PROCESSED]


@pytest.mark.parametrize(
    "tamper",
    [
        lambda h, b: (h, b + b" "),
        lambda h, b: ({**h, "x-shopify-hmac-sha256": "bm9wZQ=="}, b),
        lambda h, b: ({**h, "x-shopify-hmac-sha256": "not base64!"}, b),
        lambda h, b: ({k: v for k, v in h.items() if k != "x-shopify-hmac-sha256"}, b),
        lambda h, b: ({**h, "x-shopify-shop-domain": "other.myshopify.com"}, b),
    ],
)
def test_unsigned_or_altered_webhooks_are_refused(
    store: Store, tamper: Callable[[dict[str, str], bytes], tuple[dict[str, str], bytes]]
) -> None:
    headers, body = tamper(*signed("orders/create", {"id": 1}, "wh1", store.shop.domain))
    with pytest.raises(BadSignatureError):
        receive(store.admin, store.clock, store.external.shopify.credentials, headers, body)
    with store.sessions() as db:
        assert db.scalars(select(WebhookDeliveryRow)).all() == []


def test_uninstalling_stops_writes(store: Store) -> None:
    _, order_id = store.order()
    store.deliver("app/uninstalled", {"id": 5}, "wh1")
    store.process()
    assert error(store.refund(order_id, 1000)) == "connection_read_only"


def test_a_privacy_request_erases_the_customer(store: Store) -> None:
    _, order_id = store.order()
    customer = store.row(order_id).customer_id
    store.deliver("customers/redact", {"customer": {"id": 1}}, "wh1")
    assert store.process() == [DeliveryStatus.PROCESSED]
    with store.sessions() as db:
        assert db.get_one(CustomerRow, customer).full_name == "Erased customer"
    assert store.row(order_id).shipping_address["line1"] == "erased"


# ------------------------------------------------------------------ configuration


def test_only_development_stores_are_accepted(store: Store) -> None:
    store.shop.development = False
    with pytest.raises(ShopifyConfigError, match="development store"):
        store.sync.order(store.shop.add_order(1))


def test_credentials_come_from_the_environment_and_stay_hidden() -> None:
    env = {
        "SHOPIFY_SHOP": "Demo.myshopify.com",
        "SHOPIFY_ACCESS_TOKEN": "shpat_x",
        "SHOPIFY_WEBHOOK_SECRET": "s",
    }
    found = credentials_from_env(env)
    assert found == {"demo.myshopify.com": Credentials("shpat_x", "s")}
    assert "shpat_x" not in repr(found)
    assert credentials_from_env({"SHOPIFY_SHOP": "demo"}) == {}


def test_throttling_is_retried(store: Store) -> None:
    answers = iter([httpx.Response(429)])
    store.shop.before = lambda _op: next(answers, None)
    assert store.order()[1]
