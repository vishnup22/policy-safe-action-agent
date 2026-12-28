"""The domain registration contract.

A domain pack declares its actions, facts, reason codes and read tools once. Policy loading,
the executor and the agents look packs up by name; a policy file names its domain with an
optional `domain:` header.
"""

from __future__ import annotations

import hashlib
import importlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from psa.core.workflow import Workflow
from psa.domain.events import EventType
from psa.domain.intents import ActionArgsBase, ActionIntent, action_name, register_args

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from psa.policy.facts import FactSpec
    from psa.tools.context import ToolContext

Json = dict[str, Any]
Gateways = Mapping[str, Any]
ExtraEvent = tuple[EventType, Json]

DEFAULT_DOMAIN = "ecommerce"
BUILTIN = {"ecommerce": "psa.domains.ecommerce", "growth": "psa.domains.growth"}


def _no_events(_intent: ActionIntent, _result: Json) -> list[ExtraEvent]:
    return []


@dataclass(frozen=True)
class ExternalCall:
    """The part of an action that leaves the database. Must be idempotent on `key`."""

    call: Callable[[Gateways, Json, str], Json]
    """Perform the effect; raise ToolFailure on error."""
    lookup: Callable[[Gateways, Json, str], Json | None]
    """Find an effect that already happened under `key`, without causing one."""


@dataclass(frozen=True)
class ActionSpec:
    args_model: type[ActionArgsBase]
    description: str
    apply: Callable[[ToolContext, ActionIntent, Json | None], Json]
    """Write the effect to the system of record. Receives the external receipt, if any."""
    prepare: Callable[[ToolContext, ActionIntent], Json | None] | None = None
    """Under the resource lock, return the external request to make, or None for none."""
    external: ExternalCall | None = None
    lock: Callable[[Session, ActionIntent], None] | None = None
    """Lock the affected resource before facts are read, so decisions on it serialise."""
    free_text: frozenset[str] = frozenset()
    """Argument fields worded by the model. They never make a request 'different'."""
    amount: Callable[[ActionArgsBase], int] | None = None
    """Money the action moves or promises, in cents, for budgets and reservations."""
    resource: Callable[[ActionArgsBase], str | None] = lambda _args: None
    """The record the action changes, for reservations and audit."""
    session_customer: str | None = None
    """Argument that defaults to the signed-in customer, so a model never has to guess an id.
    An id given explicitly is kept, and policy decides on it."""
    events: Callable[[ActionIntent, Json], list[ExtraEvent]] = _no_events
    writes_through: bool = False
    """Safe on records owned by a connected provider: the change reaches the provider, or there
    is nothing to tell it. Other actions are refused on such records."""

    @property
    def name(self) -> str:
        return action_name(self.args_model)

    def __post_init__(self) -> None:
        if (self.prepare is None) != (self.external is None):
            raise ValueError(f"{self.name}: `prepare` and `external` go together")


@dataclass(frozen=True)
class DomainPack:
    name: str
    actions: Mapping[str, ActionSpec]
    facts: Mapping[str, FactSpec]
    reason_codes: frozenset[str]
    fact_source: Callable[[Session], Any]
    read_tools: Mapping[str, Any] = field(default_factory=dict[str, Any])
    workflows: Mapping[str, Workflow] = field(default_factory=dict[str, Workflow])

    def __post_init__(self) -> None:
        for name, spec in self.actions.items():
            if name != spec.name:
                raise ValueError(f"action '{name}' is registered as '{spec.name}'")
        register_args(*(spec.args_model for spec in self.actions.values()))


_PACKS: dict[str, DomainPack] = {}


def register_domain(pack: DomainPack) -> DomainPack:
    if _PACKS.setdefault(pack.name, pack) is not pack:
        raise ValueError(f"domain '{pack.name}' is already registered")
    return pack


def domain_pack(name: str) -> DomainPack:
    if name not in _PACKS and name in BUILTIN:
        importlib.import_module(BUILTIN[name])
    try:
        return _PACKS[name]
    except KeyError:
        raise KeyError(f"unknown domain '{name}'") from None


def idempotency_key(scope: str, spec: ActionSpec, args: ActionArgsBase) -> str:
    """Same scope + action + business arguments => same key, however the reason is worded."""
    data = {
        name: sorted(value) if isinstance(value, list) else value  # pyright: ignore[reportUnknownArgumentType, reportUnknownVariableType]
        for name, value in args.model_dump(mode="json").items()
        if name not in spec.free_text
    }
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return f"idem_{hashlib.sha256(f'{scope}|{canonical}'.encode()).hexdigest()[:32]}"
