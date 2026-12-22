"""One conversation turn: a lease instead of a held lock, and progress saved after every step.

A turn can take minutes of model time, so it must not hold a transaction. The lease keeps
turns of one conversation from interleaving; if the process dies, the lease expires and the
next turn tells the model what happened in the meantime.
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy.orm import Session, sessionmaker

from psa.clock import Clock
from psa.domain import Event, EventType
from psa.llm import LLMClient, NativeMessage
from psa.store import UnknownConversationError, transaction
from psa.store.models import ConversationRow, LLMTranscriptRow
from psa.tools import ToolContext, Workspace

LEASE = timedelta(minutes=15)
"""Longer than any single model call; renewed at every step."""


class ConversationBusyError(RuntimeError):
    """Another turn of this conversation is still running."""


class TurnLostError(RuntimeError):
    """This turn's lease expired and another turn took over. It must not write anything."""


def _take_lease(sessions: sessionmaker[Session], clock: Clock, conversation_id: str) -> str | None:
    with transaction(sessions) as db:
        row = db.get(ConversationRow, conversation_id, with_for_update=True)
        if row is None:
            raise UnknownConversationError(conversation_id)
        now = clock.now()
        if row.turn_token and row.turn_expires_at and row.turn_expires_at > now:
            return None
        row.turn_token = secrets.token_hex(16)
        row.turn_expires_at = now + LEASE
        return row.turn_token


@dataclass
class Turn:
    ws: Workspace
    llm: LLMClient
    token: str
    transcript: list[NativeMessage] = field(default_factory=list[NativeMessage])

    @classmethod
    def start(cls, ws: Workspace, llm: LLMClient, text: str, *, wait_s: float = 30.0) -> Turn:
        """Wait for the conversation's previous turn, then record the customer's message."""
        deadline = time.monotonic() + wait_s
        while (token := _take_lease(ws.sessions, ws.clock, ws.conversation_id)) is None:
            if time.monotonic() >= deadline:
                raise ConversationBusyError(ws.conversation_id)
            time.sleep(0.05)
        turn = cls(ws, llm, token)
        ws.fence = turn._check
        with ws.open() as ctx:
            row = _transcript_row(ctx.db, ws.conversation_id)
            notes = turn._unseen(ctx, row)
            message = ctx.log.append(
                ws.conversation_id,
                EventType.USER_MESSAGE,
                at=ws.clock.now(),
                payload={"text": text},
            )
            turn.transcript = [*row.messages, *notes, llm.user_message(text)]
            turn._store(row, message.seq)
        return turn

    def save(self, transcript: list[NativeMessage]) -> None:
        self.transcript = transcript
        with self.ws.open() as ctx:
            self._store(_transcript_row(ctx.db, self.ws.conversation_id))

    def finish(self, reply: str, transcript: list[NativeMessage] | None = None) -> None:
        if transcript is not None:
            self.transcript = transcript
        with self.ws.open() as ctx:
            message = ctx.log.append(
                self.ws.conversation_id,
                EventType.AGENT_MESSAGE,
                at=self.ws.clock.now(),
                payload={"text": reply},
            )
            row = _transcript_row(ctx.db, self.ws.conversation_id)
            self.transcript = [*self.transcript, *self._unseen(ctx, row, message)]
            self._store(row, message.seq)
            self._release(ctx.db)

    def abandon(self) -> None:
        """Give the conversation back after an unexpected error."""
        with transaction(self.ws.sessions) as db:
            row = db.get(ConversationRow, self.ws.conversation_id, with_for_update=True)
            if row is not None and row.turn_token == self.token:
                row.turn_token = row.turn_expires_at = None

    # ------------------------------------------------------------------ internals

    def _check(self, row: ConversationRow) -> None:
        if row.turn_token != self.token:
            raise TurnLostError(row.conversation_id)
        row.turn_expires_at = self.ws.clock.now() + LEASE

    def _release(self, db: Session) -> None:
        row = db.get(ConversationRow, self.ws.conversation_id)
        assert row is not None
        row.turn_token = row.turn_expires_at = None

    def _store(self, row: LLMTranscriptRow, synced_seq: int | None = None) -> None:
        row.messages = list(self.transcript)
        row.updated_at = self.ws.clock.now()
        if synced_seq is not None:
            row.synced_seq = synced_seq

    def _unseen(self, ctx: ToolContext, row: LLMTranscriptRow, *own: Event) -> list[NativeMessage]:
        """Notes about events the model hasn't seen: approvals, reminders, recovered actions."""
        mine = {e.seq for e in (*self.ws.events, *own)}
        notes: list[str] = []
        for event in ctx.log.read(self.ws.conversation_id, after=row.synced_seq):
            if event.seq in mine:
                continue
            if event.type is EventType.AGENT_MESSAGE:
                notes.append(str(event.payload["text"]))
            elif event.type is EventType.ACTION_EXECUTED:
                notes.append(f"An action was completed: {event.payload['result']}")
        if not notes:
            return []
        text = "[Support system update, not from the customer] " + "\n".join(notes)
        return [self.llm.user_message(text)]


def _transcript_row(db: Session, conversation_id: str) -> LLMTranscriptRow:
    row = db.get(LLMTranscriptRow, conversation_id, with_for_update=True)
    if row is None:
        raise UnknownConversationError(conversation_id)
    return row
