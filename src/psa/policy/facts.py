"""Fact framework.

Facts are the ONLY inputs to policy decisions. Each fact is computed from the system of
record plus the structured intent arguments and the authenticated session. Nothing here ever
reads conversation text or `intent.justification`. Each domain pack declares its own facts.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from psa.clock import Clock
from psa.domain.intents import ActionIntent

FactValue = int | str | bool


class FactType(StrEnum):
    INT = "int"
    STR = "str"
    BOOL = "bool"


@dataclass(frozen=True)
class MissingFact:
    """A fact that could not be resolved. Policies treat this as fail-closed."""

    reason: str


CUSTOMER = "customer"
AUTONOMOUS = "autonomous"


@dataclass(frozen=True)
class SessionContext:
    """Server-side session state. `identity_verified` is set by the verification flow only."""

    conversation_id: str
    customer_id: str | None
    identity_verified: bool
    principal: str = CUSTOMER
    """Who the agent acts for: a customer in a conversation, or the business itself."""


@dataclass
class FactContext:
    intent: ActionIntent
    session: SessionContext
    source: Any
    """The domain's read-only access to its system of record (its FactSource protocol)."""
    clock: Clock
    _cache: dict[object, Any] = field(default_factory=dict[object, Any])
    _now: datetime | None = None

    @property
    def now(self) -> datetime:
        # One consistent "now" per evaluation, even if the clock moves.
        if self._now is None:
            self._now = self.clock.now()
        return self._now

    def once[T](self, key: object, load: Callable[[], T]) -> T:
        """Read a record at most once per evaluation, so every fact sees the same version."""
        if key not in self._cache:
            self._cache[key] = load()
        return self._cache[key]


Resolver = Callable[[FactContext], FactValue | MissingFact]


@dataclass(frozen=True)
class FactSpec:
    name: str
    type: FactType
    description: str
    resolve: Resolver
    actions: frozenset[Any] | None = None
    """Actions for which this fact is meaningful; None means all actions."""
    allowed_values: frozenset[str] | None = None
    """For STR facts with a closed vocabulary; policies are validated against it."""


@dataclass(frozen=True)
class ResolvedFacts:
    values: Mapping[str, FactValue]
    missing: Mapping[str, str]


def resolve_facts(
    names: Iterable[str], ctx: FactContext, specs: Mapping[str, FactSpec] | None = None
) -> ResolvedFacts:
    """Resolve the given facts. Unknown names are reported as missing (fail closed)."""
    if specs is None:
        from psa.core.registry import DEFAULT_DOMAIN, domain_pack

        specs = domain_pack(DEFAULT_DOMAIN).facts
    values: dict[str, FactValue] = {}
    missing: dict[str, str] = {}
    for name in sorted(set(names)):
        spec = specs.get(name)
        if spec is None:
            missing[name] = "unknown fact"
            continue
        result = spec.resolve(ctx)
        if isinstance(result, MissingFact):
            missing[name] = result.reason
        else:
            values[name] = result
    return ResolvedFacts(values=values, missing=missing)
