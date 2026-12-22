"""A business objective: what to improve, with which workflows, and how carefully."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from psa.autonomy.budget import RunBudget
from psa.clock import Clock
from psa.core.registry import domain_pack
from psa.store import new_id
from psa.store.platform import ObjectiveRow, ObjectiveStatus


class ObjectiveConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    domain: str = "growth"
    policy_set: str = "larkspur-growth"
    workflows: tuple[str, ...] = Field(min_length=1)
    holdout_rate: float = Field(default=0.2, ge=0, le=0.9)
    """Share of subjects that get nothing, so the effect can be measured."""
    ranker: str = "rules"
    strategy: str = "rules"
    subjects_per_run: int = Field(default=50, ge=1, le=500)
    interval_hours: int | None = Field(default=None, ge=1)
    """Run automatically this often; None means only when started by a person."""
    budget: RunBudget = RunBudget()


def create_objective(
    db: Session,
    clock: Clock,
    *,
    name: str,
    config: ObjectiveConfig,
    created_by: str,
    target: float | None = None,
) -> ObjectiveRow:
    known = domain_pack(config.domain).workflows
    unknown = set(config.workflows) - set(known)
    if unknown:
        raise ValueError(f"unknown workflows: {', '.join(sorted(unknown))}")
    row = ObjectiveRow(
        objective_id=new_id("obj"),
        name=name,
        workflow=config.workflows[0] if len(config.workflows) == 1 else "portfolio",
        metric=known[config.workflows[0]].metric,
        target=target,
        status=ObjectiveStatus.ACTIVE,
        config=config.model_dump(mode="json"),
        created_by=created_by,
        created_at=clock.now(),
    )
    db.add(row)
    db.flush()
    return row
