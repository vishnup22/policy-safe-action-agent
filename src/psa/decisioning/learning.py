"""Builds a ranker from the outcome ledger. The ledger is the only state."""

from __future__ import annotations

from datetime import timedelta
from random import Random

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from psa.core.workflow import Workflow
from psa.decisioning.rankers import (
    AverageRanker,
    ContextualRanker,
    Observation,
    RandomRanker,
    Ranker,
    RuleRanker,
)
from psa.store.platform import OutcomeRow, TreatmentRow

RANKERS = ("rules", "random", "average", "contextual")
ATTRIBUTION_WINDOW = timedelta(days=30)


def observations(db: Session, objective_id: str, workflow: Workflow) -> list[Observation]:
    """Assignments whose result is final, oldest first. Holdouts count as doing nothing."""
    margin = func.coalesce(func.sum(OutcomeRow.revenue_cents - OutcomeRow.cost_cents), 0)
    rows = db.execute(
        select(TreatmentRow.context, TreatmentRow.option, margin)
        .join(OutcomeRow, OutcomeRow.treatment_id == TreatmentRow.treatment_id)
        .where(
            TreatmentRow.objective_id == objective_id,
            TreatmentRow.subject_key.startswith(f"{workflow.name}:", autoescape=True),
        )
        .group_by(TreatmentRow.treatment_id)
        .order_by(TreatmentRow.assigned_at, TreatmentRow.treatment_id)
    ).all()
    return [Observation(context, option, int(cents) / 100) for context, option, cents in rows]


def build_ranker(
    name: str,
    workflow: Workflow,
    sessions: sessionmaker[Session],
    objective_id: str,
    rng: Random,
) -> Ranker:
    rules = RuleRanker(workflow.preference)
    ranker: Ranker
    match name:
        case "rules":
            return rules
        case "random":
            return RandomRanker(rng)
        case "average":
            ranker = AverageRanker(rng)
        case "contextual":
            ranker = ContextualRanker(workflow.features, rng, rules)
        case _:
            raise ValueError(f"unknown ranker '{name}'; choose from {', '.join(RANKERS)}")
    with sessions() as db:
        for observation in observations(db, objective_id, workflow):
            ranker.learn(observation)
    return ranker
