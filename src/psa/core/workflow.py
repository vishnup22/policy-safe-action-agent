"""How a domain describes work an autonomous run may do.

A workflow finds subjects (a customer, a product, an order) and lists the options for each,
always including doing nothing. It never acts: the chosen option is an ordinary action
proposal that policy, limits and approvals still decide.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

from psa.domain.intents import ActionArgsBase

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

NOTHING = "none"


@dataclass(frozen=True)
class Option:
    id: str
    description: str
    args: ActionArgsBase | None = None
    cost_cents: int = 0
    """The most this option can cost, for run budgets."""


DO_NOTHING = Option(NOTHING, "Do nothing")


@dataclass(frozen=True)
class Subject:
    key: str
    """Identifies the assignment, e.g. customer and month. Each key is treated once."""
    options: tuple[Option, ...]
    """Actions only; doing nothing is always added."""
    context: dict[str, float] = field(default_factory=dict[str, float])
    """Numeric features for ranking. Keep personal data out: this is stored for analysis."""
    customer_id: str | None = None


@dataclass(frozen=True)
class Workflow:
    name: str
    description: str
    metric: str
    features: tuple[str, ...]
    find: Callable[[Session, datetime, int], Sequence[Subject]]
    """(db, now, limit) -> subjects worth considering now, best first."""
    preference: tuple[str, ...]
    """Option ids in the order the rule-based baseline prefers them."""
