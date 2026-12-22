"""Actions the business takes on its own initiative: offers, messages and price changes."""

from __future__ import annotations

from datetime import timedelta
from typing import Literal

from pydantic import Field
from sqlalchemy.orm import Session

from psa.core.registry import ActionSpec, ExternalCall, Gateways, Json
from psa.domain import ActionArgsBase, ActionIntent
from psa.store import new_id
from psa.store.models import CustomerRow
from psa.store.platform import OfferRow, OfferStatus, ProductRow
from psa.tools.context import ToolContext
from psa.tools.errors import NotFoundError
from psa.tools.messages import MessageGateway

OPT_OUT = "Don't want messages like this? Reply STOP and we won't send them."

MARKETING = {
    "reminder": (
        "Still thinking about us?",
        "New pieces are in at the shop. Come and have a look.",
    ),
    "win_back": ("We'd love to see you again", "Here is a thank-you for coming back."),
    "repeat": ("Something to go with your last order", "Here are a few things other people like."),
}
SERVICE = {
    "late_delivery": (
        "Your order is taking longer than planned",
        "We're sorry: your order {order_id} is late. We're following it up with the carrier. "
        "You can ask for help, a cancellation or a refund at any time.",
    ),
}


class SendOfferArgs(ActionArgsBase):
    action: Literal["send_offer"] = "send_offer"
    customer_id: str
    template: Literal["win_back", "repeat"]
    channel: Literal["email"] = "email"
    discount_percent: int = Field(ge=1, le=100)
    max_discount_cents: int = Field(gt=0, description="The discount never exceeds this")
    valid_days: int = Field(ge=1, le=90)


class SendMessageArgs(ActionArgsBase):
    action: Literal["send_message"] = "send_message"
    customer_id: str
    purpose: Literal["marketing", "service"]
    template: Literal["reminder", "late_delivery"]
    channel: Literal["email"] = "email"
    order_id: str | None = None


class ChangePriceArgs(ActionArgsBase):
    action: Literal["change_price"] = "change_price"
    sku: str
    new_price_cents: int = Field(gt=0)


def _args[A: ActionArgsBase](intent: ActionIntent, model: type[A]) -> A:
    assert isinstance(intent.args, model)
    return intent.args


def lock_customer(db: Session, intent: ActionIntent) -> None:
    """Serialises contact with one customer, so contact limits can't be raced."""
    customer_id = getattr(intent.args, "customer_id", None)
    db.get(CustomerRow, customer_id, with_for_update=True, populate_existing=True)


def _product(db: Session, sku: str) -> ProductRow | None:
    return db.query(ProductRow).filter_by(sku=sku).with_for_update().one_or_none()


def lock_product(db: Session, intent: ActionIntent) -> None:
    _product(db, _args(intent, ChangePriceArgs).sku)


def _messages(gateways: Gateways) -> MessageGateway:
    return gateways["messages"]


def _send(gateways: Gateways, request: Json, key: str) -> Json:
    sent = _messages(gateways).send(**request, idempotency_key=key)
    return {"message_id": sent.message_id, "gateway": _messages(gateways).name}


def _find(gateways: Gateways, _request: Json, key: str) -> Json | None:
    sent = _messages(gateways).find(idempotency_key=key)
    return {"message_id": sent.message_id, "gateway": _messages(gateways).name} if sent else None


def _message(customer_id: str, channel: str, subject: str, *lines: str) -> Json:
    body = "\n\n".join(lines)
    return {"recipient_id": customer_id, "channel": channel, "subject": subject, "body": body}


def prepare_offer(_ctx: ToolContext, intent: ActionIntent) -> Json:
    args = _args(intent, SendOfferArgs)
    subject, body = MARKETING[args.template]
    terms = (
        f"{args.discount_percent}% off your next order, up to ${args.max_discount_cents / 100:.2f}"
        f", for {args.valid_days} days. It's optional and changes nothing about earlier orders "
        "or your right to return them."
    )
    return _message(args.customer_id, args.channel, subject, body, terms, OPT_OUT)


def record_offer(ctx: ToolContext, intent: ActionIntent, receipt: Json | None) -> Json:
    args = _args(intent, SendOfferArgs)
    assert receipt is not None
    now = ctx.clock.now()
    offer = OfferRow(
        offer_id=new_id("off"),
        customer_id=args.customer_id,
        conversation_id=intent.conversation_id,
        kind=args.template,
        channel=args.channel,
        discount_percent=args.discount_percent,
        max_cost_cents=args.max_discount_cents,
        message=args.template,
        status=OfferStatus.SENT,
        idempotency_key=intent.idempotency_key,
        intent_id=intent.intent_id,
        created_at=now,
        expires_at=now + timedelta(days=args.valid_days),
    )
    ctx.db.add(offer)
    ctx.db.flush()
    return {**receipt, "offer_id": offer.offer_id, "expires_at": offer.expires_at.isoformat()}


def prepare_message(_ctx: ToolContext, intent: ActionIntent) -> Json:
    args = _args(intent, SendMessageArgs)
    if args.template in SERVICE:
        subject, body = SERVICE[args.template]
        return _message(
            args.customer_id, args.channel, subject, body.format(order_id=args.order_id)
        )
    subject, body = MARKETING[args.template]
    return _message(args.customer_id, args.channel, subject, body, OPT_OUT)


def record_message(_ctx: ToolContext, _intent: ActionIntent, receipt: Json | None) -> Json:
    assert receipt is not None
    return receipt


def change_price(ctx: ToolContext, intent: ActionIntent, _receipt: Json | None) -> Json:
    args = _args(intent, ChangePriceArgs)
    product = _product(ctx.db, args.sku)
    if product is None:
        raise NotFoundError(f"product {args.sku}")
    before = product.price_cents
    product.price_cents = args.new_price_cents
    product.updated_at = ctx.clock.now()
    ctx.db.flush()
    return {"sku": args.sku, "old_price_cents": before, "new_price_cents": args.new_price_cents}


def _customer(args: ActionArgsBase) -> str:
    return f"customer:{getattr(args, 'customer_id')}"  # noqa: B009


def _offer_cost(args: ActionArgsBase) -> int:
    assert isinstance(args, SendOfferArgs)
    return args.max_discount_cents


MESSAGE_CALL = ExternalCall(call=_send, lookup=_find)
ACTIONS = {
    spec.name: spec
    for spec in (
        ActionSpec(
            args_model=SendOfferArgs,
            description="Send a customer an optional, time-limited discount.",
            apply=record_offer,
            prepare=prepare_offer,
            external=MESSAGE_CALL,
            lock=lock_customer,
            amount=_offer_cost,
            resource=_customer,
        ),
        ActionSpec(
            args_model=SendMessageArgs,
            description="Send a customer one of the approved messages.",
            apply=record_message,
            prepare=prepare_message,
            external=MESSAGE_CALL,
            lock=lock_customer,
            resource=_customer,
            writes_through=True,
        ),
        ActionSpec(
            args_model=ChangePriceArgs,
            description="Change a product's price.",
            apply=change_price,
            lock=lock_product,
            resource=lambda args: f"product:{getattr(args, 'sku')}",  # noqa: B009
        ),
    )
}
