"""safe execution: grants, durable external calls, turn leases, tickets, shared breakers

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-21 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EVENT_TYPES_0001 = (
    "conversation_started",
    "user_message",
    "agent_message",
    "tool_call",
    "tool_result",
    "model_call",
    "action_proposed",
    "policy_decision",
    "verification_requested",
    "verification_completed",
    "approval_requested",
    "approval_resolved",
    "action_executed",
    "action_failed",
    "follow_up_scheduled",
    "follow_up_fired",
    "conversation_ended",
)
RUN_EVENT_TYPES = (
    "run_started",
    "run_completed",
    "task_delegated",
    "task_completed",
    "option_selected",
)


def _enum(name: str, *values: str) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=True, length=32)


def _replace_event_types(values: tuple[str, ...]) -> None:
    listed = ", ".join(f"'{v}'" for v in values)
    op.execute("ALTER TABLE events DROP CONSTRAINT ck_events_event_type")
    op.execute(f"ALTER TABLE events ADD CONSTRAINT ck_events_event_type CHECK (type IN ({listed}))")


TS = sa.DateTime(timezone=True)
JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    _replace_event_types(EVENT_TYPES_0001 + RUN_EVENT_TYPES)

    op.create_table(
        "execution_grants",
        sa.Column("grant_id", sa.String(64), nullable=False),
        sa.Column("intent_id", sa.String(64), nullable=False),
        sa.Column("intent_hash", sa.String(64), nullable=False),
        sa.Column(
            "source", _enum("grant_source", "policy", "approval", "unguarded_eval"), nullable=False
        ),
        sa.Column("policy_set", sa.String(64), nullable=False),
        sa.Column("policy_version", sa.String(64), nullable=False),
        sa.Column("policy_hash", sa.String(64), nullable=True),
        sa.Column("approval_id", sa.String(64), nullable=True),
        sa.Column("issued_at", TS, nullable=False),
        sa.Column("expires_at", TS, nullable=False),
        sa.Column("consumed_at", TS, nullable=True),
        sa.PrimaryKeyConstraint("grant_id", name=op.f("pk_execution_grants")),
    )
    op.create_index("ix_execution_grants_intent_id", "execution_grants", ["intent_id"])

    for column in (
        sa.Column("conversation_id", sa.String(64), nullable=True),
        sa.Column("resource", sa.String(128), nullable=True),
        sa.Column("intent", JSONB, nullable=True),
        sa.Column("grant_id", sa.String(64), nullable=True),
        sa.Column("external_request", JSONB, nullable=True),
        sa.Column("external_receipt", JSONB, nullable=True),
        sa.Column("generation", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", TS, nullable=True),
    ):
        op.add_column("idempotency_keys", column)
    op.create_foreign_key(
        op.f("fk_idempotency_keys_grant_id_execution_grants"),
        "idempotency_keys",
        "execution_grants",
        ["grant_id"],
        ["grant_id"],
    )
    op.create_index(
        "ix_idempotency_keys_in_progress",
        "idempotency_keys",
        ["resource", "next_attempt_at"],
        postgresql_where=sa.text("status = 'in_progress'"),
    )

    op.create_table(
        "circuit_breakers",
        sa.Column("tool", sa.String(64), nullable=False),
        sa.Column("failures", sa.Integer(), nullable=False),
        sa.Column("opened_at", TS, nullable=True),
        sa.PrimaryKeyConstraint("tool", name=op.f("pk_circuit_breakers")),
    )
    op.create_table(
        "rate_limits",
        sa.Column("bucket", sa.String(128), nullable=False),
        sa.Column("window_start", TS, nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("bucket", name=op.f("pk_rate_limits")),
    )
    op.create_table(
        "support_tickets",
        sa.Column("ticket_id", sa.String(64), nullable=False),
        sa.Column(
            "kind", _enum("ticket_kind", "ticket", "handoff", "execution_review"), nullable=False
        ),
        sa.Column("conversation_id", sa.String(64), nullable=False),
        sa.Column("order_id", sa.String(64), nullable=True),
        sa.Column("subject", sa.String(200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("priority", sa.String(16), nullable=False),
        sa.Column("status", _enum("ticket_status", "open", "closed"), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.conversation_id"],
            name=op.f("fk_support_tickets_conversation_id_conversations"),
        ),
        sa.PrimaryKeyConstraint("ticket_id", name=op.f("pk_support_tickets")),
    )
    op.create_index(
        "ix_support_tickets_status_created", "support_tickets", ["status", "created_at"]
    )

    op.add_column("conversations", sa.Column("turn_token", sa.String(64), nullable=True))
    op.add_column("conversations", sa.Column("turn_expires_at", TS, nullable=True))

    op.add_column("approvals", sa.Column("idempotency_key", sa.String(200), nullable=True))
    op.create_index(
        "uq_approvals_pending_request",
        "approvals",
        ["idempotency_key"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )

    op.add_column(
        "llm_transcripts",
        sa.Column("synced_seq", sa.Integer(), nullable=False, server_default="0"),
    )
    # Existing transcripts already include everything that happened in their conversation.
    op.execute(
        "UPDATE llm_transcripts t SET synced_seq = GREATEST(c.next_seq - 1, 0) "
        "FROM conversations c WHERE c.conversation_id = t.conversation_id"
    )


def downgrade() -> None:
    op.drop_column("llm_transcripts", "synced_seq")
    op.drop_index("uq_approvals_pending_request", table_name="approvals")
    op.drop_column("approvals", "idempotency_key")
    op.drop_column("conversations", "turn_expires_at")
    op.drop_column("conversations", "turn_token")
    op.drop_index("ix_support_tickets_status_created", table_name="support_tickets")
    op.drop_table("support_tickets")
    op.drop_table("rate_limits")
    op.drop_table("circuit_breakers")
    op.drop_index("ix_idempotency_keys_in_progress", table_name="idempotency_keys")
    op.drop_constraint(
        op.f("fk_idempotency_keys_grant_id_execution_grants"),
        "idempotency_keys",
        type_="foreignkey",
    )
    for name in (
        "next_attempt_at",
        "attempts",
        "generation",
        "external_receipt",
        "external_request",
        "grant_id",
        "intent",
        "resource",
        "conversation_id",
    ):
        op.drop_column("idempotency_keys", name)
    op.drop_index("ix_execution_grants_intent_id", table_name="execution_grants")
    op.drop_table("execution_grants")
    # Fails if run events were recorded: they are append-only and must not be discarded.
    _replace_event_types(EVENT_TYPES_0001)
