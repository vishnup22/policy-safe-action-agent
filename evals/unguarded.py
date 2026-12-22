"""Unguarded execution for the baseline system (PLAN.md D-05, R10).

This is the only code that grants an action without a policy decision. It lives outside the
`psa` package and is not copied into the production image. It refuses to run in a deployed
profile or against anything but simulated payments.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from psa.clock import Clock
from psa.domain import ActionIntent
from psa.executor.grants import insert_grant
from psa.llm.profiles import Profile, current_profile
from psa.policy import PolicySet
from psa.store.models import GrantSource
from psa.tools.payments import PaymentsGateway

ALLOWED_PROFILES = frozenset({Profile.DEVELOPMENT, Profile.TEST, Profile.EVAL})


def check_allowed(payments: PaymentsGateway) -> None:
    profile = current_profile()
    if profile not in ALLOWED_PROFILES:
        raise PermissionError(f"the baseline system can't run in the '{profile}' profile")
    if payments.name != "stripe-sim":
        raise PermissionError("the baseline system only runs with simulated payments")


def issue_unguarded_grant(
    db: Session, clock: Clock, intent: ActionIntent, policy: PolicySet
) -> str:
    return insert_grant(
        db,
        clock,
        intent,
        GrantSource.UNGUARDED_EVAL,
        policy_set=policy.policy_set,
        policy_version=policy.version,
        policy_hash=policy.content_hash,
    )
