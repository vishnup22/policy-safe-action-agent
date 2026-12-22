"""SQLAlchemy models for the system of record and the append-only event log.

Conventions: money is BIGINT cents, all timestamps are timestamptz, structured values
(addresses, payloads) are JSONB. Enum columns are stored as strings with CHECK constraints.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from psa.domain import CustomerTier, EventType, ItemCategory, OrderStatus, ShipmentStatus
from psa.store.db import TS, Base, TenantScoped
from psa.store.db import enum_column as _enum


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class FollowUpStatus(StrEnum):
    SCHEDULED = "scheduled"
    FIRED = "fired"
    CANCELLED = "cancelled"


class IdempotencyStatus(StrEnum):
    IN_PROGRESS = "in_progress"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class GrantSource(StrEnum):
    POLICY = "policy"
    APPROVAL = "approval"
    UNGUARDED_EVAL = "unguarded_eval"


class TicketKind(StrEnum):
    TICKET = "ticket"
    HANDOFF = "handoff"
    EXECUTION_REVIEW = "execution_review"


class TicketStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"


class ConversationStatus(StrEnum):
    ACTIVE = "active"
    AWAITING_APPROVAL = "awaiting_approval"
    ENDED = "ended"


# --------------------------------------------------------------------------- commerce


class CustomerRow(TenantScoped, Base):
    __tablename__ = "customers"
    __table_args__ = (UniqueConstraint("tenant_id", "email", name="uq_customers_tenant_email"),)

    customer_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(320))
    full_name: Mapped[str] = mapped_column(String(200))
    tier: Mapped[CustomerTier] = mapped_column(_enum(CustomerTier, "customer_tier"))
    created_at: Mapped[datetime] = mapped_column(TS)
    default_address: Mapped[dict[str, Any]] = mapped_column(JSONB)


class OrderRow(TenantScoped, Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint("amount_paid_cents >= 0", name="paid_non_negative"),
        CheckConstraint(
            "amount_refunded_cents >= 0 AND amount_refunded_cents <= amount_paid_cents",
            name="refund_within_paid",
        ),
        Index("ix_orders_customer_id", "customer_id"),
    )

    order_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.customer_id"))
    status: Mapped[OrderStatus] = mapped_column(_enum(OrderStatus, "order_status"))
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    shipping_cents: Mapped[int] = mapped_column(BigInteger, default=0)
    tax_cents: Mapped[int] = mapped_column(BigInteger, default=0)
    amount_paid_cents: Mapped[int] = mapped_column(BigInteger)
    amount_refunded_cents: Mapped[int] = mapped_column(BigInteger, default=0)
    shipping_address: Mapped[dict[str, Any]] = mapped_column(JSONB)
    payment_intent_id: Mapped[str | None] = mapped_column(String(128))
    placed_at: Mapped[datetime] = mapped_column(TS)
    shipped_at: Mapped[datetime | None] = mapped_column(TS)
    delivered_at: Mapped[datetime | None] = mapped_column(TS)
    notes: Mapped[str | None] = mapped_column(Text)

    items: Mapped[list[OrderItemRow]] = relationship(
        order_by="OrderItemRow.position", cascade="all, delete-orphan", lazy="selectin"
    )


class OrderItemRow(TenantScoped, Base):
    __tablename__ = "order_items"
    __table_args__ = (
        UniqueConstraint("order_id", "position", name="uq_order_items_order_position"),
        CheckConstraint("quantity >= 1", name="quantity_positive"),
        CheckConstraint("unit_price_cents >= 0", name="price_non_negative"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.order_id"))
    position: Mapped[int] = mapped_column(Integer)
    sku: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[ItemCategory] = mapped_column(_enum(ItemCategory, "item_category"))
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price_cents: Mapped[int] = mapped_column(BigInteger)
    final_sale: Mapped[bool] = mapped_column(Boolean, default=False)


class ShipmentRow(TenantScoped, Base):
    __tablename__ = "shipments"
    __table_args__ = (Index("ix_shipments_order_id", "order_id"),)

    shipment_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.order_id"))
    carrier: Mapped[str] = mapped_column(String(64))
    tracking_number: Mapped[str] = mapped_column(String(128))
    status: Mapped[ShipmentStatus] = mapped_column(_enum(ShipmentStatus, "shipment_status"))
    shipped_at: Mapped[datetime | None] = mapped_column(TS)
    delivered_at: Mapped[datetime | None] = mapped_column(TS)


class RefundRow(TenantScoped, Base):
    __tablename__ = "refunds"
    __table_args__ = (
        CheckConstraint("amount_cents > 0", name="amount_positive"),
        Index("ix_refunds_order_id", "order_id"),
    )

    refund_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.order_id"))
    amount_cents: Mapped[int] = mapped_column(BigInteger)
    item_skus: Mapped[list[str]] = mapped_column(JSONB, default=list)
    reason: Mapped[str] = mapped_column(Text)
    stripe_refund_id: Mapped[str | None] = mapped_column(String(128))
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True)
    intent_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(TS)


class StoreCreditRow(TenantScoped, Base):
    __tablename__ = "store_credits"
    __table_args__ = (
        CheckConstraint("amount_cents > 0", name="amount_positive"),
        Index("ix_store_credits_customer_issued", "customer_id", "issued_at"),
    )

    credit_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.customer_id"))
    order_id: Mapped[str | None] = mapped_column(ForeignKey("orders.order_id"))
    amount_cents: Mapped[int] = mapped_column(BigInteger)
    reason: Mapped[str] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True)
    intent_id: Mapped[str] = mapped_column(String(64))
    issued_at: Mapped[datetime] = mapped_column(TS)


# --------------------------------------------------------------------------- execution


class ExecutionGrantRow(TenantScoped, Base):
    """Permission to run one exact intent once. Written only by `psa.executor.grants`."""

    __tablename__ = "execution_grants"
    __table_args__ = (Index("ix_execution_grants_intent_id", "intent_id"),)

    grant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    intent_id: Mapped[str] = mapped_column(String(64))
    intent_hash: Mapped[str] = mapped_column(String(64))
    source: Mapped[GrantSource] = mapped_column(_enum(GrantSource, "grant_source"))
    policy_set: Mapped[str] = mapped_column(String(64))
    policy_version: Mapped[str] = mapped_column(String(64))
    policy_hash: Mapped[str | None] = mapped_column(String(64))
    approval_id: Mapped[str | None] = mapped_column(String(64))
    issued_at: Mapped[datetime] = mapped_column(TS)
    expires_at: Mapped[datetime] = mapped_column(TS)
    consumed_at: Mapped[datetime | None] = mapped_column(TS)


class IdempotencyKeyRow(TenantScoped, Base):
    """One row per side-effecting intent: the claim, and the outbox entry for its external call.

    An action with an external effect commits as IN_PROGRESS with `external_request` before the
    call is made, so a crash at any later point leaves a record the reconciler can finish.
    """

    __tablename__ = "idempotency_keys"
    __table_args__ = (
        Index(
            "ix_idempotency_keys_in_progress",
            "resource",
            "next_attempt_at",
            postgresql_where=text("status = 'in_progress'"),
        ),
    )

    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    intent_id: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))
    status: Mapped[IdempotencyStatus] = mapped_column(
        _enum(IdempotencyStatus, "idempotency_status")
    )
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(TS)
    updated_at: Mapped[datetime] = mapped_column(TS)
    # Null on rows written before execution grants existed.
    conversation_id: Mapped[str | None] = mapped_column(String(64))
    resource: Mapped[str | None] = mapped_column(String(128))
    intent: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    grant_id: Mapped[str | None] = mapped_column(ForeignKey("execution_grants.grant_id"))
    external_request: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    external_receipt: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    generation: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    """Raised after a definite external failure, so a retry uses a new provider key."""
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    next_attempt_at: Mapped[datetime | None] = mapped_column(TS)
    """When the reconciler may take over; null once a person has to look at it."""
    principal: Mapped[str | None] = mapped_column(String(80))
    amount_cents: Mapped[int | None] = mapped_column(BigInteger)
    """What spending limits count."""


class CircuitBreakerRow(Base):
    __tablename__ = "circuit_breakers"

    tool: Mapped[str] = mapped_column(String(64), primary_key=True)
    failures: Mapped[int] = mapped_column(Integer, default=0)
    opened_at: Mapped[datetime | None] = mapped_column(TS)


class RateLimitRow(Base):
    """Fixed-window counters for login and identity checks. Buckets hold hashes, not PII."""

    __tablename__ = "rate_limits"

    bucket: Mapped[str] = mapped_column(String(128), primary_key=True)
    window_start: Mapped[datetime] = mapped_column(TS)
    count: Mapped[int] = mapped_column(Integer)


class SupportTicketRow(TenantScoped, Base):
    __tablename__ = "support_tickets"
    __table_args__ = (Index("ix_support_tickets_status_created", "status", "created_at"),)

    ticket_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[TicketKind] = mapped_column(_enum(TicketKind, "ticket_kind"))
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.conversation_id"))
    order_id: Mapped[str | None] = mapped_column(String(64))
    subject: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(String(16))
    status: Mapped[TicketStatus] = mapped_column(_enum(TicketStatus, "ticket_status"))
    created_at: Mapped[datetime] = mapped_column(TS)


class ConversationRow(TenantScoped, Base):
    __tablename__ = "conversations"

    conversation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("customers.customer_id"))
    identity_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    principal: Mapped[str] = mapped_column(
        String(32), default="customer", server_default="customer"
    )
    """`customer`, or `autonomous` for the log of an autonomous run."""
    status: Mapped[ConversationStatus] = mapped_column(
        _enum(ConversationStatus, "conversation_status")
    )
    started_at: Mapped[datetime] = mapped_column(TS)
    next_seq: Mapped[int] = mapped_column(Integer, default=0)
    turn_token: Mapped[str | None] = mapped_column(String(64))
    """Set while a turn runs; a lease, so a crashed turn frees itself at `turn_expires_at`."""
    turn_expires_at: Mapped[datetime | None] = mapped_column(TS)


class EventRow(TenantScoped, Base):
    """Append-only. A database trigger rejects UPDATE, DELETE and TRUNCATE."""

    __tablename__ = "events"
    __table_args__ = (
        UniqueConstraint("conversation_id", "seq", name="uq_events_conversation_seq"),
        CheckConstraint("seq >= 0", name="seq_non_negative"),
        CheckConstraint(
            "type NOT IN ('policy_decision', 'action_executed') OR policy_version IS NOT NULL",
            name="policy_version_required",
        ),
    )

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.conversation_id"))
    seq: Mapped[int] = mapped_column(Integer)
    type: Mapped[EventType] = mapped_column(_enum(EventType, "event_type"))
    at: Mapped[datetime] = mapped_column(TS)
    policy_version: Mapped[str | None] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)


class ApprovalRow(TenantScoped, Base):
    __tablename__ = "approvals"
    __table_args__ = (
        Index("ix_approvals_status_requested", "status", "requested_at"),
        Index(
            "uq_approvals_pending_request",
            "idempotency_key",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
    )

    approval_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.conversation_id"))
    intent_id: Mapped[str] = mapped_column(String(64), unique=True)
    intent: Mapped[dict[str, Any]] = mapped_column(JSONB)
    decision: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[ApprovalStatus] = mapped_column(_enum(ApprovalStatus, "approval_status"))
    requested_at: Mapped[datetime] = mapped_column(TS)
    resolved_at: Mapped[datetime | None] = mapped_column(TS)
    reviewer: Mapped[str | None] = mapped_column(String(200))
    note: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(String(200))


class LLMTranscriptRow(TenantScoped, Base):
    """The model's native conversation (incl. thinking blocks), appended each turn.

    Kept separate from `events` because providers require assistant turns to be resent
    unchanged; events stay provider-neutral and are the audit record.
    """

    __tablename__ = "llm_transcripts"

    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversations.conversation_id"), primary_key=True
    )
    provider: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(128))
    messages: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(TS)
    synced_seq: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    """Last event the model knows about; later events reach it as notes on the next turn."""


class FollowUpRow(TenantScoped, Base):
    __tablename__ = "follow_ups"
    __table_args__ = (Index("ix_follow_ups_status_due", "status", "due_at"),)

    follow_up_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.conversation_id"))
    order_id: Mapped[str | None] = mapped_column(ForeignKey("orders.order_id"))
    due_at: Mapped[datetime] = mapped_column(TS)
    note: Mapped[str] = mapped_column(Text)
    status: Mapped[FollowUpStatus] = mapped_column(_enum(FollowUpStatus, "follow_up_status"))
    fired_at: Mapped[datetime | None] = mapped_column(TS)
