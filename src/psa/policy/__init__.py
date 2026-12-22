"""Deterministic, versioned policy engine. The LLM proposes; this decides."""

from typing import TYPE_CHECKING

from psa.policy.engine import decide, evaluate, required_facts
from psa.policy.facts import (
    AUTONOMOUS,
    CUSTOMER,
    FactContext,
    FactSpec,
    FactType,
    MissingFact,
    ResolvedFacts,
    SessionContext,
    resolve_facts,
)
from psa.policy.loader import (
    PolicyIssue,
    PolicyLoadError,
    PolicyRegistry,
    load_policy,
    parse_policy,
    validate_policy,
)
from psa.policy.schema import Op, PolicySet, Rule

if TYPE_CHECKING:
    from psa.domains.ecommerce.facts import FACTS, FactSource


def __getattr__(name: str) -> object:
    # Commerce names kept importable from here; loaded lazily because packs import this package.
    if name in {"FACTS", "FactSource"}:
        from psa.domains.ecommerce import facts

        return getattr(facts, name)
    raise AttributeError(name)


__all__ = [
    "AUTONOMOUS",
    "CUSTOMER",
    "FACTS",
    "FactContext",
    "FactSource",
    "FactSpec",
    "FactType",
    "MissingFact",
    "Op",
    "PolicyIssue",
    "PolicyLoadError",
    "PolicyRegistry",
    "PolicySet",
    "ResolvedFacts",
    "Rule",
    "SessionContext",
    "decide",
    "evaluate",
    "load_policy",
    "parse_policy",
    "required_facts",
    "resolve_facts",
    "validate_policy",
]
