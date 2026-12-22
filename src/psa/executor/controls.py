"""Tenant-wide controls that hold whatever the policy allows: kill switches and spending limits.

Checked in the transaction that issues the grant. Limit rows are locked first, so concurrent
actions can't each see room for themselves.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import BigInteger, cast, func, or_, select
from sqlalchemy.orm import Session

from psa.clock import Clock
from psa.core.registry import ActionSpec
from psa.domain import ActionIntent
from psa.executor.executor import ExecutionResult, ExecutionStatus
from psa.policy import AUTONOMOUS, PolicyRegistry, PolicySet, SessionContext
from psa.store.db import CURRENT_TENANT
from psa.store.models import IdempotencyKeyRow, IdempotencyStatus
from psa.store.platform import (
    Autonomy,
    ConnectionMode,
    ConnectionRow,
    ExternalRecordRow,
    SpendingLimitRow,
    TenantRow,
    TenantStatus,
)

ANY_ACTION = "*"
FRESH_FOR = timedelta(minutes=2)
"""A connected record read longer ago than this is too old to decide on."""


def _blocked(code: str, why: str) -> ExecutionResult:
    return ExecutionResult(ExecutionStatus.FAILED, error_code=code, error=why)


def tenant(db: Session) -> TenantRow | None:
    return db.scalars(select(TenantRow).where(TenantRow.tenant_id == CURRENT_TENANT)).one_or_none()


def autonomy(db: Session) -> Autonomy:
    row = tenant(db)
    return row.autonomy if row is not None else Autonomy.OFF


def active_policy(db: Session, registry: PolicyRegistry, policy_set: str) -> PolicySet:
    """The version the tenant has chosen, or the newest."""
    row = tenant(db)
    version = row.policies.get(policy_set) if row is not None else None
    return registry.get(policy_set, version) if version else registry.latest(policy_set)


def check_switches(
    db: Session, spec: ActionSpec, session: SessionContext
) -> ExecutionResult | None:
    """Suspended tenants and paused actions stop everyone; autonomy OFF stops autonomous runs."""
    row = tenant(db)
    if row is None or row.status is not TenantStatus.ACTIVE:
        return _blocked("tenant_suspended", "this account can't make changes right now")
    if spec.name in row.settings.get("paused_actions", []):
        return _blocked("action_paused", f"{spec.name} is paused by an administrator")
    if session.principal == AUTONOMOUS and row.autonomy is Autonomy.OFF:
        return _blocked("autonomy_off", "autonomous actions are switched off")
    return None


def check_connection(
    db: Session, clock: Clock, spec: ActionSpec, resource: str | None
) -> tuple[ConnectionMode | None, ExecutionResult | None]:
    """How far we may go with a record that belongs to a connected provider, if it does."""
    if resource is None:
        return None, None
    kind, _, ours = resource.partition(":")
    found = db.execute(
        select(ConnectionRow.mode, ExternalRecordRow.synced_at)
        .join(ConnectionRow, ConnectionRow.connection_id == ExternalRecordRow.connection_id)
        .where(ExternalRecordRow.kind == kind, ExternalRecordRow.internal_id == ours)
    ).first()
    if found is None:
        return None, None
    mode, synced_at = found
    if mode is ConnectionMode.READ_ONLY:
        return mode, _blocked("connection_read_only", "the connected store is read-only")
    if not spec.writes_through:
        return mode, _blocked(
            "not_supported", f"{spec.name} isn't available for records in the connected store"
        )
    if synced_at < clock.now() - FRESH_FOR:
        return mode, _blocked("stale_facts", "the connected store couldn't be read just now")
    return mode, None


def check_limits(
    db: Session, clock: Clock, spec: ActionSpec, intent: ActionIntent
) -> ExecutionResult | None:
    limits = db.scalars(
        select(SpendingLimitRow)
        .where(
            SpendingLimitRow.tenant_id == CURRENT_TENANT,
            or_(SpendingLimitRow.action == spec.name, SpendingLimitRow.action == ANY_ACTION),
        )
        .order_by(SpendingLimitRow.limit_id)
        .with_for_update()
    ).all()
    amount: int = spec.amount(intent.args) if spec.amount else 0
    for limit in limits:
        cents_used = func.coalesce(func.sum(IdempotencyKeyRow.amount_cents), 0)
        used = select(func.count(), cast(cents_used, BigInteger)).where(
            IdempotencyKeyRow.tenant_id == CURRENT_TENANT,
            IdempotencyKeyRow.status != IdempotencyStatus.FAILED,
            IdempotencyKeyRow.updated_at > clock.now() - timedelta(hours=limit.window_hours),
        )
        if limit.action != ANY_ACTION:
            used = used.where(IdempotencyKeyRow.action == limit.action)
        row = db.execute(used).one()
        count, cents = int(row[0]), int(row[1])
        over = (limit.max_count is not None and count + 1 > limit.max_count) or (
            limit.max_cents is not None and cents + amount > limit.max_cents
        )
        if over:
            return _blocked(
                "limit_reached",
                f"the {limit.window_hours}-hour limit for "
                f"{'all actions' if limit.action == ANY_ACTION else limit.action} is used up",
            )
    return None
