"""What one step of a conversation can use: a short transaction, the session identity, policy."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from sqlalchemy.orm import Session, sessionmaker

from psa.clock import Clock
from psa.domain import Event
from psa.policy import PolicySet, SessionContext
from psa.store import CommerceRepo, EventLog, UnknownConversationError, transaction
from psa.store.models import ConversationRow
from psa.tools.faults import FaultInjector


@dataclass
class ToolContext:
    db: Session
    clock: Clock
    session: SessionContext
    policy: PolicySet
    log: EventLog
    faults: FaultInjector = field(default_factory=FaultInjector)

    @property
    def repo(self) -> CommerceRepo:
        return CommerceRepo(self.db)


@dataclass
class Workspace:
    """Opens one short transaction per step, with the conversation row locked.

    No transaction may stay open across a model call or an external call, so nothing here is
    kept between steps except the events this workspace appended.
    """

    sessions: sessionmaker[Session]
    clock: Clock
    conversation_id: str
    policy: PolicySet
    faults: FaultInjector = field(default_factory=FaultInjector)
    fence: Callable[[ConversationRow], None] | None = None
    """Raises if this worker no longer owns the conversation's turn."""
    events: list[Event] = field(default_factory=list[Event])

    @contextmanager
    def open(self, *, fenced: bool = True) -> Iterator[ToolContext]:
        """`fenced=False` is for recording something that has already happened."""
        appended: list[Event] = []
        with transaction(self.sessions) as db:
            row = db.get(ConversationRow, self.conversation_id, with_for_update=True)
            if row is None:
                raise UnknownConversationError(self.conversation_id)
            if fenced and self.fence is not None:
                self.fence(row)
            yield ToolContext(
                db=db,
                clock=self.clock,
                session=SessionContext(
                    conversation_id=row.conversation_id,
                    customer_id=row.customer_id,
                    identity_verified=row.identity_verified,
                    principal=row.principal,
                ),
                policy=self.policy,
                log=EventLog(db, appended=appended),
                faults=self.faults,
            )
        self.events.extend(appended)
