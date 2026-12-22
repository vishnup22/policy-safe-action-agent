"""business platform: tenants with row-level security, operators, objectives, runs, outcomes

Rows that exist before this migration belong to the tenant `default`.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-21 21:48:43.432097
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


CURRENT_TENANT = sa.text(
    "COALESCE(NULLIF(current_setting('psa.tenant'::text, true), ''::text), 'default'::text)"
)

SHARED_TABLES = ("circuit_breakers", "rate_limits")
"""Infrastructure counters without tenant data."""
APPEND_ONLY = ("events", "access_log", "outcomes")
TENANT_TABLES = (
    "approvals",
    "connections",
    "consents",
    "conversation_keys",
    "conversations",
    "customers",
    "execution_grants",
    "external_records",
    "follow_ups",
    "idempotency_keys",
    "llm_transcripts",
    "objectives",
    "offers",
    "operators",
    "order_items",
    "orders",
    "products",
    "refunds",
    "runs",
    "shipments",
    "spending_limits",
    "store_credits",
    "support_tickets",
    "treatments",
    "webhook_deliveries",
)

# Roles belong to the whole server, so another schema's migration may have created it already.
CREATE_ROLE = """
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'psa_app') THEN
        BEGIN
            CREATE ROLE psa_app NOLOGIN;
        EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL;
        END;
    END IF;
    IF NOT pg_has_role(current_user, 'psa_app', 'MEMBER') THEN
        EXECUTE 'GRANT psa_app TO ' || quote_ident(current_user);
    END IF;
    EXECUTE 'GRANT USAGE ON SCHEMA ' || quote_ident(current_schema()) || ' TO psa_app';
    EXECUTE 'GRANT USAGE ON ALL SEQUENCES IN SCHEMA ' || quote_ident(current_schema())
        || ' TO psa_app';
END
$$
"""


def _isolate_tenants() -> None:
    op.execute(CREATE_ROLE)
    op.execute(
        "INSERT INTO tenants (tenant_id, name, status, autonomy, policies, settings, created_at) "
        "VALUES ('default', 'Larkspur Goods', 'active', 'off', '{}', '{}', now())"
    )
    for table in (*TENANT_TABLES, *APPEND_ONLY, "tenants"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} TO psa_app "
            "USING (tenant_id = current_setting('psa.tenant', true)) "
            "WITH CHECK (tenant_id = current_setting('psa.tenant', true))"
        )
    op.execute("GRANT SELECT, UPDATE ON tenants TO psa_app")
    for table in APPEND_ONLY:
        op.execute(f"GRANT SELECT, INSERT ON {table} TO psa_app")
    for table in (*TENANT_TABLES, *SHARED_TABLES):
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO psa_app")
    for table in ("access_log", "outcomes"):
        op.execute(
            f"CREATE TRIGGER {table}_no_update_delete BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION psa_events_append_only()"
        )


EVENT_TYPES_0003 = (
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
    "run_started",
    "run_completed",
    "task_delegated",
    "task_completed",
    "option_selected",
)
NEW_EVENT_TYPES = ("action_shadowed",)


def _set_event_types(change: str) -> None:
    """Rebuild the event type check, with or without NEW_EVENT_TYPES."""
    added = "".join(f", '{name}'" for name in NEW_EVENT_TYPES) if change == "add" else ""
    listed = ", ".join(f"'{name}'" for name in EVENT_TYPES_0003)
    op.execute("ALTER TABLE events DROP CONSTRAINT ck_events_event_type")
    op.execute(
        f"ALTER TABLE events ADD CONSTRAINT ck_events_event_type CHECK (type IN ({listed}{added}))"
    )


def upgrade() -> None:
    _set_event_types("add")
    op.create_table(
        "access_log",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("operator_id", sa.String(length=64), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("resource", sa.String(length=200), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_access_log")),
    )
    op.create_index("ix_access_log_tenant_at", "access_log", ["tenant_id", "at"], unique=False)
    op.create_table(
        "connections",
        sa.Column("connection_id", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("account", sa.String(length=200), nullable=False),
        sa.Column(
            "mode",
            sa.Enum(
                "read_only",
                "shadow",
                "live",
                name="connection_mode",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("sync_state", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
        sa.PrimaryKeyConstraint("connection_id", name=op.f("pk_connections")),
        sa.UniqueConstraint("provider", "account", name="uq_connections_provider_account"),
    )
    op.create_table(
        "objectives",
        sa.Column("objective_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("workflow", sa.String(length=64), nullable=False),
        sa.Column("metric", sa.String(length=64), nullable=False),
        sa.Column("target", sa.Float(), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "active",
                "paused",
                "archived",
                name="objective_status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
        sa.PrimaryKeyConstraint("objective_id", name=op.f("pk_objectives")),
    )
    op.create_table(
        "operators",
        sa.Column("operator_id", sa.String(length=64), nullable=False),
        sa.Column("username", sa.String(length=200), nullable=False),
        sa.Column(
            "role",
            sa.Enum(
                "viewer",
                "reviewer",
                "manager",
                "admin",
                name="operator_role",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "active",
                "disabled",
                name="operator_status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("password_hash", sa.String(length=256), nullable=True),
        sa.Column("external_subject", sa.String(length=320), nullable=True),
        sa.Column("token_epoch", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
        sa.PrimaryKeyConstraint("operator_id", name=op.f("pk_operators")),
        sa.UniqueConstraint("external_subject", name=op.f("uq_operators_external_subject")),
        sa.UniqueConstraint("username", name=op.f("uq_operators_username")),
    )
    op.create_table(
        "products",
        sa.Column("product_id", sa.String(length=64), nullable=False),
        sa.Column("sku", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("price_cents", sa.BigInteger(), nullable=False),
        sa.Column("cost_cents", sa.BigInteger(), nullable=True),
        sa.Column("stock", sa.Integer(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
        sa.PrimaryKeyConstraint("product_id", name=op.f("pk_products")),
        sa.UniqueConstraint("tenant_id", "sku", name="uq_products_tenant_sku"),
    )
    op.create_table(
        "spending_limits",
        sa.Column("limit_id", sa.String(length=64), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("window_hours", sa.Integer(), nullable=False),
        sa.Column("max_cents", sa.BigInteger(), nullable=True),
        sa.Column("max_count", sa.Integer(), nullable=True),
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
        sa.CheckConstraint("window_hours > 0", name=op.f("ck_spending_limits_window_positive")),
        sa.PrimaryKeyConstraint("limit_id", name=op.f("pk_spending_limits")),
        sa.UniqueConstraint("tenant_id", "action", "window_hours", name="uq_spending_limits_scope"),
    )
    op.create_table(
        "tenants",
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "active",
                "suspended",
                name="tenant_status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column(
            "autonomy",
            sa.Enum(
                "off",
                "shadow",
                "live",
                name="tenant_autonomy",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("policies", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("settings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", name=op.f("pk_tenants")),
    )
    op.create_table(
        "consents",
        sa.Column("customer_id", sa.String(length=64), nullable=False),
        sa.Column("channel", sa.String(length=32), nullable=False),
        sa.Column("granted", sa.Boolean(), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.customer_id"],
            name=op.f("fk_consents_customer_id_customers"),
        ),
        sa.PrimaryKeyConstraint("customer_id", "channel", name=op.f("pk_consents")),
    )
    op.create_table(
        "external_records",
        sa.Column("connection_id", sa.String(length=64), nullable=False),
        sa.Column("external_id", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("internal_id", sa.String(length=64), nullable=False),
        sa.Column("version_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
        sa.ForeignKeyConstraint(
            ["connection_id"],
            ["connections.connection_id"],
            name=op.f("fk_external_records_connection_id_connections"),
        ),
        sa.PrimaryKeyConstraint("connection_id", "external_id", name=op.f("pk_external_records")),
        sa.UniqueConstraint("connection_id", "internal_id", name="uq_external_records_internal"),
    )
    op.create_table(
        "webhook_deliveries",
        sa.Column("delivery_id", sa.String(length=64), nullable=False),
        sa.Column("connection_id", sa.String(length=64), nullable=False),
        sa.Column("external_id", sa.String(length=128), nullable=False),
        sa.Column("topic", sa.String(length=64), nullable=False),
        sa.Column("resource_id", sa.String(length=128), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "received",
                "processed",
                "ignored",
                "failed",
                name="delivery_status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("error", sa.String(length=300), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
        sa.ForeignKeyConstraint(
            ["connection_id"],
            ["connections.connection_id"],
            name=op.f("fk_webhook_deliveries_connection_id_connections"),
        ),
        sa.PrimaryKeyConstraint("delivery_id", name=op.f("pk_webhook_deliveries")),
        sa.UniqueConstraint("connection_id", "external_id", name="uq_webhook_deliveries_external"),
    )
    op.create_index(
        "ix_webhook_deliveries_due",
        "webhook_deliveries",
        ["next_attempt_at"],
        unique=False,
        postgresql_where=sa.text("status = 'received'"),
    )
    op.create_table(
        "conversation_keys",
        sa.Column("conversation_id", sa.String(length=64), nullable=False),
        sa.Column("wrapped_key", sa.LargeBinary(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.conversation_id"],
            name=op.f("fk_conversation_keys_conversation_id_conversations"),
        ),
        sa.PrimaryKeyConstraint("conversation_id", name=op.f("pk_conversation_keys")),
    )
    op.create_table(
        "offers",
        sa.Column("offer_id", sa.String(length=64), nullable=False),
        sa.Column("customer_id", sa.String(length=64), nullable=False),
        sa.Column("conversation_id", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("channel", sa.String(length=32), nullable=False),
        sa.Column("discount_percent", sa.Integer(), nullable=False),
        sa.Column("max_cost_cents", sa.BigInteger(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "sent",
                "accepted",
                "declined",
                "expired",
                name="offer_status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("intent_id", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.conversation_id"],
            name=op.f("fk_offers_conversation_id_conversations"),
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"], ["customers.customer_id"], name=op.f("fk_offers_customer_id_customers")
        ),
        sa.PrimaryKeyConstraint("offer_id", name=op.f("pk_offers")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_offers_idempotency_key")),
    )
    op.create_index(
        "ix_offers_customer_created", "offers", ["customer_id", "created_at"], unique=False
    )
    op.create_table(
        "runs",
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("objective_id", sa.String(length=64), nullable=False),
        sa.Column("conversation_id", sa.String(length=64), nullable=False),
        sa.Column("strategy", sa.String(length=32), nullable=False),
        sa.Column(
            "mode",
            sa.Enum(
                "off",
                "shadow",
                "live",
                name="run_mode",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "running",
                "completed",
                "stopped",
                "failed",
                name="run_status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("requested_by", sa.String(length=64), nullable=False),
        sa.Column("budget", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("usage", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.conversation_id"],
            name=op.f("fk_runs_conversation_id_conversations"),
        ),
        sa.ForeignKeyConstraint(
            ["objective_id"],
            ["objectives.objective_id"],
            name=op.f("fk_runs_objective_id_objectives"),
        ),
        sa.PrimaryKeyConstraint("run_id", name=op.f("pk_runs")),
    )
    op.create_index(
        "ix_runs_objective_started", "runs", ["objective_id", "started_at"], unique=False
    )
    op.create_index(
        "uq_runs_active_objective",
        "runs",
        ["objective_id"],
        unique=True,
        postgresql_where=sa.text("status = 'running'"),
    )
    op.create_table(
        "treatments",
        sa.Column("treatment_id", sa.String(length=64), nullable=False),
        sa.Column("objective_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("subject_key", sa.String(length=128), nullable=False),
        sa.Column("customer_id", sa.String(length=64), nullable=True),
        sa.Column("option", sa.String(length=64), nullable=False),
        sa.Column("holdout", sa.Boolean(), nullable=False),
        sa.Column("ranker", sa.String(length=64), nullable=False),
        sa.Column("propensity", sa.Float(), nullable=False),
        sa.Column("context", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=True),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.customer_id"],
            name=op.f("fk_treatments_customer_id_customers"),
        ),
        sa.ForeignKeyConstraint(
            ["objective_id"],
            ["objectives.objective_id"],
            name=op.f("fk_treatments_objective_id_objectives"),
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_treatments_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("treatment_id", name=op.f("pk_treatments")),
        sa.UniqueConstraint("objective_id", "subject_key", name="uq_treatments_subject"),
    )
    op.create_index(
        "ix_treatments_objective_assigned",
        "treatments",
        ["objective_id", "assigned_at"],
        unique=False,
    )
    op.create_table(
        "outcomes",
        sa.Column("outcome_id", sa.String(length=64), nullable=False),
        sa.Column("treatment_id", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("revenue_cents", sa.BigInteger(), nullable=False),
        sa.Column("cost_cents", sa.BigInteger(), nullable=False),
        sa.Column("simulated", sa.Boolean(), nullable=False),
        sa.Column("source_key", sa.String(length=128), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
        sa.ForeignKeyConstraint(
            ["treatment_id"],
            ["treatments.treatment_id"],
            name=op.f("fk_outcomes_treatment_id_treatments"),
        ),
        sa.PrimaryKeyConstraint("outcome_id", name=op.f("pk_outcomes")),
        sa.UniqueConstraint("treatment_id", "source_key", name="uq_outcomes_source"),
    )
    op.create_index("ix_outcomes_treatment_id", "outcomes", ["treatment_id"], unique=False)
    op.add_column(
        "approvals",
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
    )
    op.add_column(
        "conversations",
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
    )
    op.add_column(
        "conversations",
        sa.Column("principal", sa.String(length=32), server_default="customer", nullable=False),
    )
    op.add_column(
        "customers",
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
    )
    op.drop_constraint(op.f("uq_customers_email"), "customers", type_="unique")
    op.create_unique_constraint("uq_customers_tenant_email", "customers", ["tenant_id", "email"])
    op.add_column(
        "events",
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
    )
    op.add_column(
        "execution_grants",
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
    )
    op.add_column(
        "follow_ups",
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
    )
    op.add_column("idempotency_keys", sa.Column("principal", sa.String(length=80), nullable=True))
    op.add_column("idempotency_keys", sa.Column("amount_cents", sa.BigInteger(), nullable=True))
    op.add_column(
        "idempotency_keys",
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
    )
    op.add_column(
        "llm_transcripts",
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
    )
    op.add_column(
        "order_items",
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
    )
    op.add_column(
        "orders",
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
    )
    op.add_column(
        "refunds",
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
    )
    op.add_column(
        "shipments",
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
    )
    op.add_column(
        "store_credits",
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
    )
    op.add_column(
        "support_tickets",
        sa.Column("tenant_id", sa.String(length=64), server_default=CURRENT_TENANT, nullable=False),
    )
    _isolate_tenants()


def downgrade() -> None:
    _set_event_types("remove")
    op.drop_column("conversations", "principal")
    # The server-wide psa_app role stays: other databases may use it.
    for table in SHARED_TABLES:
        op.execute(f"REVOKE ALL ON {table} FROM psa_app")
    for table in (*TENANT_TABLES, "events"):
        op.execute(f"REVOKE ALL ON {table} FROM psa_app")
        op.execute(f"DROP POLICY tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.drop_column("support_tickets", "tenant_id")
    op.drop_column("store_credits", "tenant_id")
    op.drop_column("shipments", "tenant_id")
    op.drop_column("refunds", "tenant_id")
    op.drop_column("orders", "tenant_id")
    op.drop_column("order_items", "tenant_id")
    op.drop_column("llm_transcripts", "tenant_id")
    op.drop_column("idempotency_keys", "tenant_id")
    op.drop_column("idempotency_keys", "amount_cents")
    op.drop_column("idempotency_keys", "principal")
    op.drop_column("follow_ups", "tenant_id")
    op.drop_column("execution_grants", "tenant_id")
    op.drop_column("events", "tenant_id")
    op.drop_constraint("uq_customers_tenant_email", "customers", type_="unique")
    op.create_unique_constraint(
        op.f("uq_customers_email"), "customers", ["email"], postgresql_nulls_not_distinct=False
    )
    op.drop_column("customers", "tenant_id")
    op.drop_column("conversations", "tenant_id")
    op.drop_column("approvals", "tenant_id")
    op.drop_index("ix_outcomes_treatment_id", table_name="outcomes")
    op.drop_table("outcomes")
    op.drop_index("ix_treatments_objective_assigned", table_name="treatments")
    op.drop_table("treatments")
    op.drop_index(
        "uq_runs_active_objective",
        table_name="runs",
        postgresql_where=sa.text("status = 'running'"),
    )
    op.drop_index("ix_runs_objective_started", table_name="runs")
    op.drop_table("runs")
    op.drop_index("ix_offers_customer_created", table_name="offers")
    op.drop_table("offers")
    op.drop_table("conversation_keys")
    op.drop_index(
        "ix_webhook_deliveries_due",
        table_name="webhook_deliveries",
        postgresql_where=sa.text("status = 'received'"),
    )
    op.drop_table("webhook_deliveries")
    op.drop_table("external_records")
    op.drop_table("consents")
    op.drop_table("tenants")
    op.drop_table("spending_limits")
    op.drop_table("products")
    op.drop_table("operators")
    op.drop_table("objectives")
    op.drop_table("connections")
    op.drop_index("ix_access_log_tenant_at", table_name="access_log")
    op.drop_table("access_log")
