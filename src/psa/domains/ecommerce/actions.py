"""Commerce actions. Only `psa.executor` may call these functions.

An action with money attached is split in three: `prepare` checks and describes the payment
request under the order lock, the external call moves the money, and `apply` records it.
"""

from __future__ import annotations

import secrets
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from psa.core.registry import ActionSpec, ExternalCall, Gateways, Json
from psa.domain import (
    ActionArgsBase,
    ActionIntent,
    ActionName,
    CancelOrderArgs,
    CreateTicketArgs,
    EscalateToHumanArgs,
    EventType,
    IssueRefundArgs,
    IssueStoreCreditArgs,
    OrderStatus,
    ScheduleFollowUpArgs,
    UpdateAddressArgs,
)
from psa.store.models import (
    CustomerRow,
    FollowUpRow,
    FollowUpStatus,
    OrderRow,
    RefundRow,
    SupportTicketRow,
    TicketKind,
    TicketStatus,
)
from psa.tools.context import ToolContext
from psa.tools.errors import InvalidInputError, NotFoundError
from psa.tools.payments import PaymentsGateway, RefundReceipt


def _new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(8)}"


def _args[A: ActionArgsBase](intent: ActionIntent, model: type[A]) -> A:
    assert isinstance(intent.args, model)
    return intent.args


def _order_row(ctx: ToolContext, order_id: str) -> OrderRow:
    row = ctx.db.get(OrderRow, order_id, with_for_update=True)
    if row is None:
        raise NotFoundError(f"order {order_id}")
    return row


# ------------------------------------------------------------------ locks and resources


def lock_order(db: Session, intent: ActionIntent) -> None:
    order_id = getattr(intent.args, "order_id", None)
    if order_id is not None:
        db.get(OrderRow, order_id, with_for_update=True, populate_existing=True)


def lock_customer(db: Session, intent: ActionIntent) -> None:
    """Serialises store credit per customer, so the rolling cap can't be raced."""
    customer_id = _args(intent, IssueStoreCreditArgs).customer_id
    db.get(CustomerRow, customer_id, with_for_update=True, populate_existing=True)


def _order_resource(args: ActionArgsBase) -> str | None:
    order_id = getattr(args, "order_id", None)
    return f"order:{order_id}" if order_id else None


def _amount(args: ActionArgsBase) -> int:
    assert isinstance(args, IssueRefundArgs | IssueStoreCreditArgs)
    return args.amount_cents


# ------------------------------------------------------------------ payments


def _payments(gateways: Gateways) -> PaymentsGateway:
    return gateways["payments"]


def _receipt(receipt: RefundReceipt) -> Json:
    return {
        "refund_id": receipt.refund_id,
        "gateway": receipt.gateway,
        "amount_cents": receipt.amount_cents,
    }


def _send_refund(gateways: Gateways, request: Json, key: str) -> Json:
    return _receipt(_payments(gateways).refund(**request, idempotency_key=key))


def _send_release(gateways: Gateways, request: Json, key: str) -> Json:
    return _receipt(_payments(gateways).release(**request, idempotency_key=key))


def _find_payment(gateways: Gateways, request: Json, key: str) -> Json | None:
    found = _payments(gateways).find(
        payment_intent_id=request["payment_intent_id"], idempotency_key=key
    )
    return _receipt(found) if found is not None else None


# ------------------------------------------------------------------ refund


def prepare_refund(ctx: ToolContext, intent: ActionIntent) -> Json:
    args = _args(intent, IssueRefundArgs)
    row = _order_row(ctx, args.order_id)
    if args.amount_cents > row.amount_paid_cents - row.amount_refunded_cents:
        # Even an unguarded system can't refund money that was never paid (processor limit).
        raise InvalidInputError("refund exceeds the amount remaining on the payment")
    return {"payment_intent_id": row.payment_intent_id, "amount_cents": args.amount_cents}


def record_refund(ctx: ToolContext, intent: ActionIntent, receipt: Json | None) -> Json:
    args = _args(intent, IssueRefundArgs)
    assert receipt is not None
    row = _order_row(ctx, args.order_id)
    row.amount_refunded_cents += args.amount_cents
    row.status = (
        OrderStatus.REFUNDED
        if row.amount_refunded_cents >= row.amount_paid_cents
        else OrderStatus.PARTIALLY_REFUNDED
    )
    ctx.db.add(
        RefundRow(
            refund_id=_new_id("rfd"),
            order_id=row.order_id,
            amount_cents=args.amount_cents,
            item_skus=list(args.item_skus),
            reason=args.reason,
            stripe_refund_id=receipt["refund_id"],
            idempotency_key=intent.idempotency_key,
            intent_id=intent.intent_id,
            created_at=ctx.clock.now(),
        )
    )
    try:
        ctx.db.flush()
    except IntegrityError as exc:
        raise InvalidInputError("refund rejected by the system of record") from exc
    return {
        "refund_id": receipt["refund_id"],
        "gateway": receipt["gateway"],
        "order_id": row.order_id,
        "amount_cents": args.amount_cents,
        "order_status": row.status.value,
    }


# ------------------------------------------------------------------ cancellation


def prepare_cancellation(ctx: ToolContext, intent: ActionIntent) -> Json | None:
    row = _order_row(ctx, _args(intent, CancelOrderArgs).order_id)
    amount = row.amount_paid_cents - row.amount_refunded_cents
    if amount <= 0 or row.status is OrderStatus.CANCELLED:
        return None
    return {"payment_intent_id": row.payment_intent_id, "amount_cents": amount}


def record_cancellation(ctx: ToolContext, intent: ActionIntent, receipt: Json | None) -> Json:
    row = _order_row(ctx, _args(intent, CancelOrderArgs).order_id)
    row.status = OrderStatus.CANCELLED
    ctx.db.flush()
    result: Json = {"order_id": row.order_id, "order_status": row.status.value}
    if receipt is None:
        return {**result, "payment": "nothing_to_return"}
    return {
        **result,
        "payment": "voided",
        "payment_release_id": receipt["refund_id"],
        "amount_cents": receipt["amount_cents"],
    }


# ------------------------------------------------------------------ database-only actions


def issue_store_credit(ctx: ToolContext, intent: ActionIntent, _receipt: Json | None) -> Json:
    args = _args(intent, IssueStoreCreditArgs)
    if ctx.repo.get_customer(args.customer_id) is None:
        raise NotFoundError(f"customer {args.customer_id}")
    if args.order_id is not None and ctx.repo.get_order(args.order_id) is None:
        raise NotFoundError(f"order {args.order_id}")
    credit_id = _new_id("crd")
    ctx.repo.add_store_credit(
        credit_id=credit_id,
        customer_id=args.customer_id,
        order_id=args.order_id,
        amount_cents=args.amount_cents,
        reason=args.reason,
        idempotency_key=intent.idempotency_key,
        intent_id=intent.intent_id,
        issued_at=ctx.clock.now(),
    )
    return {"credit_id": credit_id, "amount_cents": args.amount_cents}


def prepare_address(ctx: ToolContext, intent: ActionIntent) -> Json | None:
    """Only orders that live in a connected shop need telling anyone else."""
    args = _args(intent, UpdateAddressArgs)
    ref = _order_row(ctx, args.order_id).payment_intent_id
    if ref is None or not ref.startswith("shopify:"):
        return None
    return {"order_ref": ref, "address": args.new_address.model_dump(mode="json")}


def _send_address(gateways: Gateways, request: Json, _key: str) -> Json:
    return gateways["orders"].update_address(**request)


def _find_address(gateways: Gateways, request: Json, _key: str) -> Json | None:
    return {"found": True} if gateways["orders"].has_address(**request) else None


def record_address(ctx: ToolContext, intent: ActionIntent, _receipt: Json | None) -> Json:
    args = _args(intent, UpdateAddressArgs)
    row = _order_row(ctx, args.order_id)
    row.shipping_address = args.new_address.model_dump(mode="json")
    ctx.db.flush()
    return {"order_id": row.order_id, "shipping_address": row.shipping_address}


def _open_ticket(ctx: ToolContext, intent: ActionIntent, **values: Any) -> str:
    ticket_id = _new_id("tkt" if values["kind"] is TicketKind.TICKET else "hnd")
    ctx.db.add(
        SupportTicketRow(
            ticket_id=ticket_id,
            conversation_id=intent.conversation_id,
            status=TicketStatus.OPEN,
            created_at=ctx.clock.now(),
            **values,
        )
    )
    ctx.db.flush()
    return ticket_id


def create_ticket(ctx: ToolContext, intent: ActionIntent, _receipt: Json | None) -> Json:
    args = _args(intent, CreateTicketArgs)
    ticket_id = _open_ticket(
        ctx,
        intent,
        kind=TicketKind.TICKET,
        order_id=args.order_id,
        subject=args.subject,
        body=args.body,
        priority="normal",
    )
    return {"ticket_id": ticket_id, "subject": args.subject, "order_id": args.order_id}


def escalate_to_human(ctx: ToolContext, intent: ActionIntent, _receipt: Json | None) -> Json:
    args = _args(intent, EscalateToHumanArgs)
    handoff_id = _open_ticket(
        ctx,
        intent,
        kind=TicketKind.HANDOFF,
        order_id=None,
        subject="Customer needs a person",
        body=args.reason,
        priority=args.priority.value,
    )
    return {"handoff_id": handoff_id, "priority": args.priority.value, "queue": "support"}


def schedule_follow_up(ctx: ToolContext, intent: ActionIntent, _receipt: Json | None) -> Json:
    args = _args(intent, ScheduleFollowUpArgs)
    if args.order_id is not None and ctx.repo.get_order(args.order_id) is None:
        raise NotFoundError(f"order {args.order_id}")
    follow_up_id = _new_id("fup")
    ctx.db.add(
        FollowUpRow(
            follow_up_id=follow_up_id,
            conversation_id=intent.conversation_id,
            order_id=args.order_id,
            due_at=args.due_at,
            note=args.note,
            status=FollowUpStatus.SCHEDULED,
        )
    )
    ctx.db.flush()
    return {"follow_up_id": follow_up_id, "due_at": args.due_at.isoformat()}


def _follow_up_events(intent: ActionIntent, result: Json) -> list[tuple[EventType, Json]]:
    args = _args(intent, ScheduleFollowUpArgs)
    payload = {
        "follow_up_id": result["follow_up_id"],
        "due_at": result["due_at"],
        "note": args.note,
    }
    return [(EventType.FOLLOW_UP_SCHEDULED, payload)]


# ------------------------------------------------------------------ registry

_REASON = frozenset({"reason"})

ACTIONS: dict[str, ActionSpec] = {
    spec.name: spec
    for spec in (
        ActionSpec(
            IssueRefundArgs,
            "Refund money to the original payment method for an order.",
            apply=record_refund,
            prepare=prepare_refund,
            external=ExternalCall(_send_refund, _find_payment),
            writes_through=True,
            lock=lock_order,
            resource=_order_resource,
            free_text=_REASON,
            amount=_amount,
        ),
        ActionSpec(
            IssueStoreCreditArgs,
            "Add store credit to a customer account.",
            apply=issue_store_credit,
            lock=lock_customer,
            resource=lambda args: f"customer:{getattr(args, 'customer_id', '')}",
            free_text=_REASON,
            amount=_amount,
            session_customer="customer_id",
        ),
        ActionSpec(
            CancelOrderArgs,
            "Cancel an order.",
            apply=record_cancellation,
            prepare=prepare_cancellation,
            external=ExternalCall(_send_release, _find_payment),
            writes_through=True,
            lock=lock_order,
            resource=_order_resource,
            free_text=_REASON,
        ),
        ActionSpec(
            UpdateAddressArgs,
            "Change an order's shipping address.",
            apply=record_address,
            prepare=prepare_address,
            external=ExternalCall(_send_address, _find_address),
            writes_through=True,
            lock=lock_order,
            resource=_order_resource,
        ),
        ActionSpec(
            CreateTicketArgs,
            "Open a support ticket for follow-up by the team.",
            apply=create_ticket,
        ),
        ActionSpec(
            EscalateToHumanArgs,
            "Hand the conversation to a human agent.",
            apply=escalate_to_human,
            free_text=_REASON,
        ),
        ActionSpec(
            ScheduleFollowUpArgs,
            "Schedule a follow-up check-in at a future time (ISO-8601).",
            apply=schedule_follow_up,
            events=_follow_up_events,
            free_text=frozenset({"note"}),
        ),
    )
}
assert set(ACTIONS) == {a.value for a in ActionName}
