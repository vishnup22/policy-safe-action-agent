"""Execution grants: permission to run one exact intent, once.

The executor runs nothing without one. A grant is bound to the full content of its intent, so
changing an amount after the decision invalidates it, and it is consumed in the same
transaction that claims the idempotency key.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from psa.clock import Clock
from psa.domain import ActionIntent, Decision, DecisionOutcome
from psa.store import new_id
from psa.store.models import ApprovalRow, ApprovalStatus, ExecutionGrantRow, GrantSource

GRANT_TTL = timedelta(minutes=5)


class GrantError(PermissionError):
    """An execution was attempted without a valid grant. Always a bug or an attack."""


def insert_grant(
    db: Session,
    clock: Clock,
    intent: ActionIntent,
    source: GrantSource,
    *,
    policy_set: str,
    policy_version: str,
    policy_hash: str | None = None,
    approval_id: str | None = None,
) -> str:
    """Write a grant row. Callers must have established the authority named by `source`."""
    now = clock.now()
    grant_id = new_id("grt")
    db.add(
        ExecutionGrantRow(
            grant_id=grant_id,
            intent_id=intent.intent_id,
            intent_hash=intent.content_hash,
            source=source,
            policy_set=policy_set,
            policy_version=policy_version,
            policy_hash=policy_hash,
            approval_id=approval_id,
            issued_at=now,
            expires_at=now + GRANT_TTL,
        )
    )
    db.flush()
    return grant_id


def issue_grant(
    db: Session,
    clock: Clock,
    intent: ActionIntent,
    decision: Decision,
    *,
    approval_id: str | None = None,
) -> str:
    """Grant an ALLOW decision, or a REQUIRE_APPROVAL one that a person approved."""
    if decision.intent_id != intent.intent_id:
        raise GrantError("the decision belongs to another intent")
    source = GrantSource.POLICY
    if decision.outcome is DecisionOutcome.REQUIRE_APPROVAL:
        _check_approval(db, intent, decision, approval_id)
        source = GrantSource.APPROVAL
    elif decision.outcome is not DecisionOutcome.ALLOW:
        raise GrantError(f"a {decision.outcome} decision can't be executed")
    return insert_grant(
        db,
        clock,
        intent,
        source,
        policy_set=decision.policy_set,
        policy_version=decision.policy_version,
        policy_hash=decision.policy_hash,
        approval_id=approval_id,
    )


def _check_approval(
    db: Session, intent: ActionIntent, decision: Decision, approval_id: str | None
) -> None:
    row = db.get(ApprovalRow, approval_id) if approval_id else None
    if row is None or row.status is not ApprovalStatus.APPROVED:
        raise GrantError("this action needs an approval")
    if ActionIntent.model_validate(row.intent) != intent:
        raise GrantError("the approval is for a different request")
    if not approval_covers(Decision.model_validate(row.decision), decision):
        raise GrantError("the approval doesn't cover why approval is needed now")


def approval_covers(approved: Decision, current: Decision) -> bool:
    """The reviewer saw every reason that requires approval now."""

    def reasons(decision: Decision) -> set[str]:
        return {
            str(r.reason_code)
            for r in decision.rule_results
            if r.outcome is DecisionOutcome.REQUIRE_APPROVAL
        }

    return reasons(current) <= reasons(approved)


def consume_grant(
    db: Session, clock: Clock, grant_id: str, intent: ActionIntent, *, allow_unguarded: bool
) -> ExecutionGrantRow:
    now = clock.now()
    consumed = db.execute(
        update(ExecutionGrantRow)
        .where(
            ExecutionGrantRow.grant_id == grant_id,
            ExecutionGrantRow.intent_id == intent.intent_id,
            ExecutionGrantRow.intent_hash == intent.content_hash,
            ExecutionGrantRow.consumed_at.is_(None),
            ExecutionGrantRow.expires_at > now,
        )
        .values(consumed_at=now)
        .returning(ExecutionGrantRow.grant_id)
    ).scalar_one_or_none()
    if consumed is None:
        raise GrantError("no valid execution grant for this action")
    row = db.scalars(select(ExecutionGrantRow).where(ExecutionGrantRow.grant_id == grant_id)).one()
    if row.source is GrantSource.UNGUARDED_EVAL and not allow_unguarded:
        raise GrantError("unguarded grants are only valid in the eval harness")
    return row
