"""Erasing a person's data on request, and forgetting old conversations.

Amounts, dates, statuses and decisions are kept: they are the financial record and contain
nothing that identifies the person once the customer row is blanked.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from psa.clock import Clock
from psa.store.models import (
    ApprovalRow,
    ApprovalStatus,
    ConversationRow,
    CustomerRow,
    EventRow,
    FollowUpRow,
    IdempotencyKeyRow,
    IdempotencyStatus,
    LLMTranscriptRow,
    OrderRow,
    RefundRow,
    ShipmentRow,
    StoreCreditRow,
    SupportTicketRow,
)
from psa.store.platform import ConsentRow, ConversationKeyRow, OfferRow
from psa.store.vault import MARK

ERASED = "erased"
OPT_OUT = "opt_out"


class ErasureBlockedError(RuntimeError):
    """Something about this person is unfinished; finish it first."""


@dataclass(frozen=True)
class Erasure:
    customer_id: str
    conversations: int
    readable_messages: int
    """Messages stored before encryption was switched on. The log can't be edited, so these stay."""


def _blank_address(address: dict[str, Any]) -> dict[str, Any]:
    return {
        "line1": ERASED,
        "line2": None,
        "city": ERASED,
        "region": "n/a",
        "postal_code": "n/a",
        "country": address["country"],
    }


def _blank_intent(intent: dict[str, Any]) -> dict[str, Any]:
    args = dict(intent["args"])
    if "new_address" in args:
        args["new_address"] = _blank_address(args["new_address"])
    for name in ("reason", "note", "body", "subject"):
        if name in args:
            args[name] = ERASED
    return {**intent, "args": args, "justification": ERASED}


def opt_out_of_marketing(db: Session, clock: Clock, customer_id: str) -> None:
    """Every channel. Only a newer subscription by the customer in the connected shop undoes it."""
    if db.get(CustomerRow, customer_id) is None:
        raise LookupError(f"customer {customer_id} not found")
    values = {"granted": False, "source": OPT_OUT, "updated_at": clock.now()}
    db.execute(
        insert(ConsentRow)
        .values(customer_id=customer_id, channel="email", **values)
        .on_conflict_do_nothing()
    )
    db.execute(update(ConsentRow).where(ConsentRow.customer_id == customer_id).values(**values))


def erase_customer(db: Session, clock: Clock, customer_id: str) -> Erasure:
    """Irreversible. Safe to repeat."""
    customer = db.get(CustomerRow, customer_id, with_for_update=True)
    if customer is None:
        raise LookupError(f"customer {customer_id} not found")
    conversations = list(
        db.scalars(
            select(ConversationRow.conversation_id).where(
                ConversationRow.customer_id == customer_id
            )
        )
    )
    orders = db.scalars(select(OrderRow).where(OrderRow.customer_id == customer_id)).all()
    order_ids = [o.order_id for o in orders]
    resources = [f"order:{o}" for o in order_ids] + [f"customer:{customer_id}"]
    approvals = db.scalars(
        select(ApprovalRow).where(ApprovalRow.conversation_id.in_(conversations))
    ).all()
    actions = db.scalars(
        select(IdempotencyKeyRow).where(
            or_(
                IdempotencyKeyRow.conversation_id.in_(conversations),
                IdempotencyKeyRow.resource.in_(resources),
            )
        )
    ).all()
    if any(a.status is ApprovalStatus.PENDING for a in approvals):
        raise ErasureBlockedError("an approval for this customer is still open")
    if any(a.status is IdempotencyStatus.IN_PROGRESS for a in actions):
        raise ErasureBlockedError("a change for this customer is still being processed")

    customer.email = f"{customer_id}@erased.invalid"
    customer.full_name = "Erased customer"
    customer.default_address = _blank_address(customer.default_address)
    for order in orders:
        order.shipping_address = _blank_address(order.shipping_address)
        order.notes = None
    for approval in approvals:
        approval.intent = _blank_intent(approval.intent)
    for action in actions:
        if action.intent is not None:
            action.intent = _blank_intent(action.intent)
        for name in ("result", "external_request"):
            value = getattr(action, name)
            if value and "shipping_address" in value:
                setattr(action, name, {**value, "shipping_address": None})
            if value and "address" in value:
                setattr(action, name, {**value, "address": None})
    in_conversations = {"synchronize_session": False}
    db.execute(
        update(ShipmentRow)
        .where(ShipmentRow.order_id.in_(order_ids))
        .values(tracking_number=ERASED),
        execution_options=in_conversations,
    )
    for model, values in (
        (SupportTicketRow, {"subject": ERASED, "body": ERASED}),
        (FollowUpRow, {"note": ERASED}),
        (LLMTranscriptRow, {"messages": []}),
    ):
        db.execute(
            update(model).where(model.conversation_id.in_(conversations)).values(**values),
            execution_options=in_conversations,
        )
    db.execute(update(RefundRow).where(RefundRow.order_id.in_(order_ids)).values(reason=ERASED))
    db.execute(
        update(StoreCreditRow)
        .where(StoreCreditRow.customer_id == customer_id)
        .values(reason=ERASED)
    )
    db.execute(update(OfferRow).where(OfferRow.customer_id == customer_id).values(message=ERASED))
    db.execute(
        update(ConsentRow)
        .where(ConsentRow.customer_id == customer_id)
        .values(granted=False, source="erasure", updated_at=clock.now())
    )
    readable = _forget(db, conversations)
    db.flush()
    return Erasure(customer_id, len(conversations), readable)


def _forget(db: Session, conversations: list[str]) -> int:
    """Destroy the keys. Returns how many messages were never encrypted."""
    db.execute(
        delete(ConversationKeyRow).where(ConversationKeyRow.conversation_id.in_(conversations))
    )
    return (
        db.scalar(
            select(func.count()).where(
                EventRow.conversation_id.in_(conversations),
                EventRow.type == "user_message",
                ~EventRow.payload["text"].has_key(MARK),
            )
        )
        or 0
    )


def forget_old_conversations(db: Session, clock: Clock, *, days: int, limit: int = 500) -> int:
    """Make the text of conversations older than `days` unreadable."""
    old = list(
        db.scalars(
            select(ConversationKeyRow.conversation_id)
            .join(
                ConversationRow,
                ConversationRow.conversation_id == ConversationKeyRow.conversation_id,
            )
            .where(ConversationRow.started_at <= clock.now() - timedelta(days=days))
            .order_by(ConversationRow.started_at)
            .limit(limit)
        )
    )
    if old:
        db.execute(
            update(LLMTranscriptRow)
            .where(LLMTranscriptRow.conversation_id.in_(old))
            .values(messages=[])
        )
        _forget(db, old)
    return len(old)
