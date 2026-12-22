"""Facts for business-initiated actions, read from the same system of record as commerce."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session

from psa.domains.growth.actions import ChangePriceArgs, SendMessageArgs, SendOfferArgs
from psa.policy.facts import (
    AUTONOMOUS,
    FactContext,
    FactSpec,
    FactType,
    FactValue,
    MissingFact,
)
from psa.store.models import (
    ApprovalRow,
    ApprovalStatus,
    ConversationRow,
    CustomerRow,
    IdempotencyKeyRow,
    IdempotencyStatus,
    OrderRow,
    SupportTicketRow,
    TicketStatus,
)
from psa.store.platform import ConsentRow, ProductRow

CONTACT_ACTIONS = ("send_offer", "send_message")
CONTACT = frozenset(CONTACT_ACTIONS)
OFFER = frozenset({"send_offer"})
MESSAGE = frozenset({"send_message"})
PRICE = frozenset({"change_price"})
CONTACT_WINDOW = timedelta(days=30)
Resolved = FactValue | MissingFact


class GrowthSource:
    def __init__(self, db: Session) -> None:
        self.db = db

    def customer_exists(self, customer_id: str) -> bool:
        return self.db.get(CustomerRow, customer_id) is not None

    def consent(self, customer_id: str, channel: str) -> bool:
        row = self.db.get(ConsentRow, (customer_id, channel))
        return row is not None and row.granted

    def contacts(self, customer_id: str, since: datetime) -> tuple[int, datetime | None]:
        """How often, and when last, we contacted the customer on our own initiative."""
        count, last = self.db.execute(
            select(func.count(), func.max(IdempotencyKeyRow.updated_at)).where(
                IdempotencyKeyRow.resource == f"customer:{customer_id}",
                IdempotencyKeyRow.action.in_(CONTACT_ACTIONS),
                IdempotencyKeyRow.status != IdempotencyStatus.FAILED,
                IdempotencyKeyRow.updated_at > since,
            )
        ).one()
        return int(count), last

    def has_open_request(self, customer_id: str) -> bool:
        """The customer is waiting for us: a ticket, a review or an unfinished change."""
        theirs = select(ConversationRow.conversation_id).where(
            ConversationRow.customer_id == customer_id
        )
        tickets = exists().where(
            SupportTicketRow.conversation_id.in_(theirs),
            SupportTicketRow.status == TicketStatus.OPEN,
        )
        approvals = exists().where(
            ApprovalRow.conversation_id.in_(theirs), ApprovalRow.status == ApprovalStatus.PENDING
        )
        changes = exists().where(
            IdempotencyKeyRow.conversation_id.in_(theirs),
            IdempotencyKeyRow.status == IdempotencyStatus.IN_PROGRESS,
        )
        return bool(self.db.scalar(select(or_(tickets, approvals, changes))))

    def order_customer(self, order_id: str) -> str | None:
        return self.db.scalar(select(OrderRow.customer_id).where(OrderRow.order_id == order_id))

    def product(self, sku: str) -> ProductRow | None:
        return self.db.scalars(select(ProductRow).where(ProductRow.sku == sku)).one_or_none()


def _customer_id(ctx: FactContext) -> str:
    args = ctx.intent.args
    assert isinstance(args, SendOfferArgs | SendMessageArgs)
    return args.customer_id


def _known(ctx: FactContext) -> bool:
    return ctx.once("customer", lambda: ctx.source.customer_exists(_customer_id(ctx)))


def _about_customer(value: FactValue, ctx: FactContext) -> Resolved:
    return value if _known(ctx) else MissingFact("customer not found")


def _consent(ctx: FactContext) -> Resolved:
    args = ctx.intent.args
    assert isinstance(args, SendOfferArgs | SendMessageArgs)
    return _about_customer(ctx.source.consent(args.customer_id, args.channel), ctx)


def _contacts(ctx: FactContext) -> tuple[int, datetime | None]:
    return ctx.once(
        "contacts", lambda: ctx.source.contacts(_customer_id(ctx), ctx.now - CONTACT_WINDOW)
    )


def _hours_since_contact(ctx: FactContext) -> Resolved:
    last = _contacts(ctx)[1]
    never = int(CONTACT_WINDOW.total_seconds() // 3600)
    return never if last is None else int((ctx.now - last).total_seconds() // 3600)


def _is_marketing(ctx: FactContext) -> Resolved:
    args = ctx.intent.args
    # A marketing template stays marketing whatever purpose the caller claims.
    return not (
        isinstance(args, SendMessageArgs)
        and args.purpose == "service"
        and args.template == "late_delivery"
    )


def _order_owned(ctx: FactContext) -> Resolved:
    args = ctx.intent.args
    assert isinstance(args, SendMessageArgs)
    if args.order_id is None:
        return False
    return ctx.source.order_customer(args.order_id) == args.customer_id


def _offer(ctx: FactContext) -> SendOfferArgs:
    assert isinstance(ctx.intent.args, SendOfferArgs)
    return ctx.intent.args


def _price_change(ctx: FactContext) -> tuple[int, int | None, int] | MissingFact:
    """(current price, unit cost, new price)"""
    args = ctx.intent.args
    assert isinstance(args, ChangePriceArgs)
    product = ctx.once("product", lambda: ctx.source.product(args.sku))
    if product is None:
        return MissingFact("product not found")
    return product.price_cents, product.cost_cents, args.new_price_cents


def _change_bps(ctx: FactContext) -> Resolved:
    change = _price_change(ctx)
    if isinstance(change, MissingFact):
        return change
    before, _, after = change
    if before <= 0:
        return MissingFact("product has no current price")
    return -(-abs(after - before) * 10_000 // before)  # rounded up, so limits can't be shaved


def _margin_bps(ctx: FactContext) -> Resolved:
    change = _price_change(ctx)
    if isinstance(change, MissingFact):
        return change
    _, cost, after = change
    if cost is None:
        return MissingFact("product cost is unknown")
    return (after - cost) * 10_000 // after


_SPECS = (
    FactSpec(
        "session.autonomous",
        FactType.BOOL,
        "The business acts on its own initiative, not in a customer conversation",
        lambda ctx: ctx.session.principal == AUTONOMOUS,
    ),
    FactSpec("customer.exists", FactType.BOOL, "Recipient is a known customer", _known, CONTACT),
    FactSpec(
        "customer.marketing_consent",
        FactType.BOOL,
        "Recipient agreed to marketing on this channel",
        _consent,
        CONTACT,
    ),
    FactSpec(
        "customer.has_open_request",
        FactType.BOOL,
        "Recipient is waiting for an answer, a review or a change",
        lambda ctx: ctx.source.has_open_request(_customer_id(ctx)),
        CONTACT,
    ),
    FactSpec(
        "customer.contacts_30d",
        FactType.INT,
        "Business-initiated messages to the recipient in the last 30 days",
        lambda ctx: _contacts(ctx)[0],
        CONTACT,
    ),
    FactSpec(
        "customer.hours_since_contact",
        FactType.INT,
        "Hours since the last business-initiated message (720 if none in 30 days)",
        _hours_since_contact,
        CONTACT,
    ),
    FactSpec(
        "intent.is_marketing", FactType.BOOL, "Message promotes something", _is_marketing, CONTACT
    ),
    FactSpec(
        "intent.order_owned_by_recipient",
        FactType.BOOL,
        "The order the message is about belongs to the recipient",
        _order_owned,
        MESSAGE,
    ),
    FactSpec(
        "intent.discount_percent",
        FactType.INT,
        "Offered discount",
        lambda ctx: _offer(ctx).discount_percent,
        OFFER,
    ),
    FactSpec(
        "intent.max_discount_cents",
        FactType.INT,
        "Most the offer can cost",
        lambda ctx: _offer(ctx).max_discount_cents,
        OFFER,
    ),
    FactSpec(
        "product.price_change_bps",
        FactType.INT,
        "Size of the price change in basis points, up or down",
        _change_bps,
        PRICE,
    ),
    FactSpec(
        "product.margin_after_bps",
        FactType.INT,
        "Gross margin at the new price, in basis points",
        _margin_bps,
        PRICE,
    ),
)
FACTS = {spec.name: spec for spec in _SPECS}
