"""The domain-neutral action intent: the only way an agent can request a side effect.

A domain registers its argument models with `register_args`; an intent's `args` is always one
of those typed models, never a free-form dict.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, SerializeAsAny

_ARGS_MODELS: dict[str, type[ActionArgsBase]] = {}


# A comment, not a docstring: Pydantic would copy it into every action's JSON schema.
# Base for action arguments. Subclasses declare `action: Literal[...]` with a default.
class ActionArgsBase(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def action_name(model: type[ActionArgsBase]) -> str:
    return str(model.model_fields["action"].default)


def register_args(*models: type[ActionArgsBase]) -> None:
    for model in models:
        name = action_name(model)
        existing = _ARGS_MODELS.setdefault(name, model)
        if existing is not model:
            raise ValueError(f"action '{name}' is already registered by {existing.__name__}")


def parse_args(data: object) -> object:
    """Turn {'action': ..., ...} into its registered model; other values pass through."""
    if not isinstance(data, Mapping):
        return data
    fields: dict[str, Any] = {str(k): v for k, v in data.items()}  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
    model = _ARGS_MODELS.get(str(fields.get("action")))
    if model is None:
        raise ValueError(f"unknown action {fields.get('action')!r}")
    return model.model_validate(fields)


class ActionIntent(BaseModel):
    """A proposed side effect. Immutable once created; identified by intent_id."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    intent_id: str = Field(pattern=r"^int_[A-Za-z0-9]{8,}$")
    conversation_id: str = Field(description="Conversation or autonomous run that proposed it")
    customer_id: str | None = Field(
        default=None, description="Authenticated/verified customer for this session, if any"
    )
    args: Annotated[SerializeAsAny[ActionArgsBase], BeforeValidator(parse_args)]
    justification: str = Field(
        min_length=1, max_length=1000, description="Agent's stated reason; never used as a fact"
    )
    proposed_at: datetime
    idempotency_key: str = Field(
        min_length=8, description="Stable across retries of the same intent"
    )

    @property
    def action(self) -> str:
        return getattr(self.args, "action")  # noqa: B009 - declared by every subclass

    @property
    def content_hash(self) -> str:
        """Binds an execution grant to exactly this intent."""
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()
