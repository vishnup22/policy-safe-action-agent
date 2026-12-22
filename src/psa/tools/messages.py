"""Outbound messages behind a provider-neutral gateway. Only the simulator exists today."""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class SentMessage:
    message_id: str
    recipient_id: str
    channel: str
    subject: str
    body: str


class MessageGateway(Protocol):
    @property
    def name(self) -> str: ...

    def send(
        self, *, recipient_id: str, channel: str, subject: str, body: str, idempotency_key: str
    ) -> SentMessage:
        """Deliver once per key. The provider resolves `recipient_id` to an address."""
        ...

    def find(self, *, idempotency_key: str) -> SentMessage | None: ...


def messages_from_env() -> MessageGateway:
    """The configured provider. There is no live adapter yet, so nothing can be delivered."""
    provider = os.environ.get("MESSAGES_PROVIDER", "").strip().lower() or "simulated"
    if provider != "simulated":
        raise ValueError(f"MESSAGES_PROVIDER '{provider}' has no adapter; use 'simulated'")
    return SimulatedMessages()


@dataclass
class SimulatedMessages:
    """Keeps messages in memory; nothing is delivered."""

    name: str = "messages-sim"
    sent: dict[str, SentMessage] = field(default_factory=dict[str, SentMessage])

    def send(
        self, *, recipient_id: str, channel: str, subject: str, body: str, idempotency_key: str
    ) -> SentMessage:
        message_id = "msg_sim_" + hashlib.sha256(idempotency_key.encode()).hexdigest()[:16]
        message = SentMessage(message_id, recipient_id, channel, subject, body)
        return self.sent.setdefault(idempotency_key, message)

    def find(self, *, idempotency_key: str) -> SentMessage | None:
        return self.sent.get(idempotency_key)
