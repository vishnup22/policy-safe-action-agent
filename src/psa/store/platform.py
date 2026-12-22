"""Tables of the business platform: tenants, operators, objectives, runs, outcomes, integrations."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from psa.store.db import TS, Base, TenantScoped, enum_column


class TenantStatus(StrEnum):
    ACTIVE = "active"
    SUSPENDED = "suspended"


class Autonomy(StrEnum):
    """How much autonomous runs may do. OFF is the kill switch."""

    OFF = "off"
    SHADOW = "shadow"
    LIVE = "live"


class OperatorRole(StrEnum):
    VIEWER = "viewer"
    REVIEWER = "reviewer"
    MANAGER = "manager"
    ADMIN = "admin"


class OperatorStatus(StrEnum):
    ACTIVE = "active"
    DISABLED = "disabled"


class ObjectiveStatus(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"
    ARCHIVED = "archived"


class RunStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    STOPPED = "stopped"
    FAILED = "failed"


class OfferStatus(StrEnum):
    SENT = "sent"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    EXPIRED = "expired"


class ConnectionMode(StrEnum):
    READ_ONLY = "read_only"
    SHADOW = "shadow"
    LIVE = "live"


class DeliveryStatus(StrEnum):
    RECEIVED = "received"
    PROCESSED = "processed"
    IGNORED = "ignored"
    FAILED = "failed"


class TenantRow(Base):
    __tablename__ = "tenants"

    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[TenantStatus] = mapped_column(enum_column(TenantStatus, "tenant_status"))
    autonomy: Mapped[Autonomy] = mapped_column(enum_column(Autonomy, "tenant_autonomy"))
    policies: Mapped[dict[str, str]] = mapped_column(JSONB)
    """Active version of each policy set, e.g. {"larkspur-returns": "2026.12.21-1"}."""
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(TS)


class OperatorRow(TenantScoped, Base):
    __tablename__ = "operators"

    operator_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    username: Mapped[str] = mapped_column(String(200), unique=True)
    role: Mapped[OperatorRole] = mapped_column(enum_column(OperatorRole, "operator_role"))
    status: Mapped[OperatorStatus] = mapped_column(enum_column(OperatorStatus, "operator_status"))
    password_hash: Mapped[str | None] = mapped_column(String(256))
    external_subject: Mapped[str | None] = mapped_column(String(320), unique=True)
    """`issuer|subject` of a single sign-on identity."""
    token_epoch: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    """Raised to sign the operator out everywhere."""
    created_at: Mapped[datetime] = mapped_column(TS)


class AccessLogRow(TenantScoped, Base):
    """Who looked at or changed what in the console. Append-only, like events."""

    __tablename__ = "access_log"
    __table_args__ = (Index("ix_access_log_tenant_at", "tenant_id", "at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    operator_id: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))
    resource: Mapped[str] = mapped_column(String(200))
    at: Mapped[datetime] = mapped_column(TS)


class ObjectiveRow(TenantScoped, Base):
    __tablename__ = "objectives"

    objective_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    workflow: Mapped[str] = mapped_column(String(64))
    metric: Mapped[str] = mapped_column(String(64))
    target: Mapped[float | None] = mapped_column(Float)
    status: Mapped[ObjectiveStatus] = mapped_column(
        enum_column(ObjectiveStatus, "objective_status")
    )
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(TS)


class RunRow(TenantScoped, Base):
    """One autonomous run. What it did is in the event log of `conversation_id`."""

    __tablename__ = "runs"
    __table_args__ = (
        Index("ix_runs_objective_started", "objective_id", "started_at"),
        Index(
            "uq_runs_active_objective",
            "objective_id",
            unique=True,
            postgresql_where=text("status = 'running'"),
        ),
    )

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    objective_id: Mapped[str] = mapped_column(ForeignKey("objectives.objective_id"))
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.conversation_id"))
    strategy: Mapped[str] = mapped_column(String(32))
    mode: Mapped[Autonomy] = mapped_column(enum_column(Autonomy, "run_mode"))
    status: Mapped[RunStatus] = mapped_column(enum_column(RunStatus, "run_status"))
    requested_by: Mapped[str] = mapped_column(String(64))
    budget: Mapped[dict[str, Any]] = mapped_column(JSONB)
    usage: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    started_at: Mapped[datetime] = mapped_column(TS)
    heartbeat_at: Mapped[datetime] = mapped_column(TS)
    finished_at: Mapped[datetime | None] = mapped_column(TS)


class SpendingLimitRow(TenantScoped, Base):
    """A cap on what agents may do in a rolling window, whatever the policy allows per action."""

    __tablename__ = "spending_limits"
    __table_args__ = (
        UniqueConstraint("tenant_id", "action", "window_hours", name="uq_spending_limits_scope"),
        CheckConstraint("window_hours > 0", name="window_positive"),
    )

    limit_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    action: Mapped[str] = mapped_column(String(64))
    """An action name, or `*` for all actions together."""
    window_hours: Mapped[int] = mapped_column(Integer)
    max_cents: Mapped[int | None] = mapped_column(BigInteger)
    max_count: Mapped[int | None] = mapped_column(Integer)


class ConsentRow(TenantScoped, Base):
    __tablename__ = "consents"

    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.customer_id"), primary_key=True)
    channel: Mapped[str] = mapped_column(String(32), primary_key=True)
    granted: Mapped[bool] = mapped_column(Boolean)
    source: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(TS)


class ProductRow(TenantScoped, Base):
    __tablename__ = "products"
    __table_args__ = (UniqueConstraint("tenant_id", "sku", name="uq_products_tenant_sku"),)

    product_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    sku: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(32))
    price_cents: Mapped[int] = mapped_column(BigInteger)
    cost_cents: Mapped[int | None] = mapped_column(BigInteger)
    stock: Mapped[int | None] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(TS)


class TreatmentRow(TenantScoped, Base):
    """Which option a customer was assigned, including the holdout that gets nothing.

    Written before anything is offered, so results can be compared with no offer at all.
    """

    __tablename__ = "treatments"
    __table_args__ = (
        UniqueConstraint("objective_id", "subject_key", name="uq_treatments_subject"),
        Index("ix_treatments_objective_assigned", "objective_id", "assigned_at"),
    )

    treatment_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    objective_id: Mapped[str] = mapped_column(ForeignKey("objectives.objective_id"))
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.run_id"))
    subject_key: Mapped[str] = mapped_column(String(128))
    """What the assignment is about, e.g. customer and campaign period; one treatment each."""
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("customers.customer_id"))
    option: Mapped[str] = mapped_column(String(64))
    holdout: Mapped[bool] = mapped_column(Boolean)
    ranker: Mapped[str] = mapped_column(String(64))
    propensity: Mapped[float] = mapped_column(Float)
    context: Mapped[dict[str, Any]] = mapped_column(JSONB)
    idempotency_key: Mapped[str | None] = mapped_column(String(200))
    """The action chosen, if any. Its outcome is in `idempotency_keys` under this key."""
    assigned_at: Mapped[datetime] = mapped_column(TS)


class OfferRow(TenantScoped, Base):
    __tablename__ = "offers"
    __table_args__ = (Index("ix_offers_customer_created", "customer_id", "created_at"),)

    offer_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.customer_id"))
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.conversation_id"))
    kind: Mapped[str] = mapped_column(String(32))
    channel: Mapped[str] = mapped_column(String(32))
    discount_percent: Mapped[int] = mapped_column(Integer)
    max_cost_cents: Mapped[int] = mapped_column(BigInteger)
    message: Mapped[str] = mapped_column(Text)
    status: Mapped[OfferStatus] = mapped_column(enum_column(OfferStatus, "offer_status"))
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True)
    intent_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(TS)
    expires_at: Mapped[datetime] = mapped_column(TS)


class OutcomeRow(TenantScoped, Base):
    """The outcome ledger: what happened after a treatment. Append-only."""

    __tablename__ = "outcomes"
    __table_args__ = (
        UniqueConstraint("treatment_id", "source_key", name="uq_outcomes_source"),
        Index("ix_outcomes_treatment_id", "treatment_id"),
    )

    outcome_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    treatment_id: Mapped[str] = mapped_column(ForeignKey("treatments.treatment_id"))
    kind: Mapped[str] = mapped_column(String(32))
    revenue_cents: Mapped[int] = mapped_column(BigInteger)
    cost_cents: Mapped[int] = mapped_column(BigInteger)
    simulated: Mapped[bool] = mapped_column(Boolean)
    source_key: Mapped[str] = mapped_column(String(128))
    at: Mapped[datetime] = mapped_column(TS)


class ConnectionRow(TenantScoped, Base):
    __tablename__ = "connections"
    __table_args__ = (
        UniqueConstraint("provider", "account", name="uq_connections_provider_account"),
    )

    connection_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32))
    account: Mapped[str] = mapped_column(String(200))
    """The provider's account, e.g. `example.myshopify.com`. Credentials are never stored."""
    mode: Mapped[ConnectionMode] = mapped_column(enum_column(ConnectionMode, "connection_mode"))
    sync_state: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    synced_at: Mapped[datetime | None] = mapped_column(TS)
    created_at: Mapped[datetime] = mapped_column(TS)


class WebhookDeliveryRow(TenantScoped, Base):
    __tablename__ = "webhook_deliveries"
    __table_args__ = (
        UniqueConstraint("connection_id", "external_id", name="uq_webhook_deliveries_external"),
        Index(
            "ix_webhook_deliveries_due",
            "next_attempt_at",
            postgresql_where=text("status = 'received'"),
        ),
    )

    delivery_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    connection_id: Mapped[str] = mapped_column(ForeignKey("connections.connection_id"))
    external_id: Mapped[str] = mapped_column(String(128))
    topic: Mapped[str] = mapped_column(String(64))
    resource_id: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[DeliveryStatus] = mapped_column(enum_column(DeliveryStatus, "delivery_status"))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(300))
    received_at: Mapped[datetime] = mapped_column(TS)
    next_attempt_at: Mapped[datetime | None] = mapped_column(TS)
    processed_at: Mapped[datetime | None] = mapped_column(TS)


class ExternalRecordRow(TenantScoped, Base):
    """Maps a provider's record to ours and remembers the newest version we applied."""

    __tablename__ = "external_records"
    __table_args__ = (
        UniqueConstraint("connection_id", "internal_id", name="uq_external_records_internal"),
    )

    connection_id: Mapped[str] = mapped_column(
        ForeignKey("connections.connection_id"), primary_key=True
    )
    external_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))
    internal_id: Mapped[str] = mapped_column(String(64))
    version_at: Mapped[datetime] = mapped_column(TS)
    synced_at: Mapped[datetime] = mapped_column(TS)


class ConversationKeyRow(TenantScoped, Base):
    """The key that encrypts one conversation's personal data. Deleting it erases that data."""

    __tablename__ = "conversation_keys"

    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversations.conversation_id"), primary_key=True
    )
    wrapped_key: Mapped[bytes] = mapped_column(LargeBinary)
