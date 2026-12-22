"""Encrypts what people wrote, so an append-only event log can still forget them.

Each conversation has its own key, itself encrypted with PSA_DATA_KEY. Deleting that row makes
the text unreadable everywhere, backups of the log included, while order, decision and rule
ids stay for audit. Decisions keep their fact snapshots; those hold ids, amounts and dates.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from sqlalchemy.orm import Session

from psa.domain import EventType
from psa.store.platform import ConversationKeyRow

MARK = "$enc"
_TEXT = "[erased]"
SENSITIVE: Mapping[EventType, Mapping[str, Any]] = {
    EventType.USER_MESSAGE: {"text": _TEXT},
    EventType.AGENT_MESSAGE: {"text": _TEXT},
    EventType.TOOL_CALL: {"args": {}},
    EventType.TOOL_RESULT: {"result": None},
    EventType.ACTION_PROPOSED: {"intent": None},
    EventType.ACTION_EXECUTED: {"result": {}},
    EventType.FOLLOW_UP_SCHEDULED: {"note": _TEXT},
    EventType.FOLLOW_UP_FIRED: {"note": _TEXT},
}
"""Encrypted fields per event type, with what is shown once the key is gone."""


@dataclass(frozen=True)
class Vault:
    master: MultiFernet = field(repr=False)

    @classmethod
    def from_keys(cls, keys: str) -> Vault:
        """Comma-separated Fernet keys: the first encrypts, the others still decrypt."""
        return cls(MultiFernet([Fernet(k.strip()) for k in keys.split(",") if k.strip()]))

    def seal(
        self, db: Session, conversation_id: str, type: EventType, payload: dict[str, Any]
    ) -> dict[str, Any]:
        fields = [f for f in SENSITIVE.get(type, {}) if payload.get(f) is not None]
        if not fields:
            return payload
        key = self._key(db, conversation_id)
        if key is None:
            wrapped = Fernet.generate_key()
            db.add(
                ConversationKeyRow(
                    conversation_id=conversation_id, wrapped_key=self.master.encrypt(wrapped)
                )
            )
            db.flush()
            key = Fernet(wrapped)
        sealed = {f: {MARK: key.encrypt(json.dumps(payload[f]).encode()).decode()} for f in fields}
        return {**payload, **sealed}

    def _key(self, db: Session, conversation_id: str) -> Fernet | None:
        row = db.get(ConversationKeyRow, conversation_id)
        return Fernet(self.master.decrypt(row.wrapped_key)) if row is not None else None


def open_payload(
    vault: Vault | None,
    db: Session,
    conversation_id: str,
    type: EventType,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """The payload in the clear, or with placeholders and `erased: true` if the key is gone."""
    sealed = {
        name: value[MARK]
        for name, value in payload.items()
        if name in SENSITIVE.get(type, {}) and isinstance(value, dict) and MARK in value
    }
    if not sealed:
        return payload
    if vault is None:
        raise RuntimeError("this conversation is encrypted; set PSA_DATA_KEY to read it")
    key = vault._key(db, conversation_id)  # pyright: ignore[reportPrivateUsage]
    if key is None:
        return {**payload, **{n: SENSITIVE[type][n] for n in sealed}, "erased": True}
    try:
        return {**payload, **{n: json.loads(key.decrypt(t)) for n, t in sealed.items()}}
    except InvalidToken as exc:
        raise RuntimeError("an event's encrypted text was altered") from exc


def vault_from_env() -> Vault | None:
    keys = os.environ.get("PSA_DATA_KEY", "").strip()
    return Vault.from_keys(keys) if keys else None
