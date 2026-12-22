"""Circuit breaker: stop calling a tool that keeps failing. State is shared in Postgres."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Protocol

from sqlalchemy import case, delete, func, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from psa.clock import Clock
from psa.store.models import CircuitBreakerRow


class Breaker(Protocol):
    def allow(self, tool: str) -> bool: ...

    def record(self, tool: str, *, ok: bool) -> None: ...


@dataclass
class CircuitBreaker:
    """In-process breaker, for tests and single-process tools."""

    clock: Clock
    threshold: int = 5
    cooldown: timedelta = timedelta(seconds=30)
    _failures: dict[str, int] = field(default_factory=dict[str, int])
    _opened_at: dict[str, datetime] = field(default_factory=dict[str, datetime])

    def allow(self, tool: str) -> bool:
        opened = self._opened_at.get(tool)
        if opened is None:
            return True
        if self.clock.now() - opened >= self.cooldown:
            del self._opened_at[tool]  # half-open: let one call through
            self._failures[tool] = self.threshold - 1
            return True
        return False

    def record(self, tool: str, *, ok: bool) -> None:
        if ok:
            self._failures.pop(tool, None)
            return
        self._failures[tool] = self._failures.get(tool, 0) + 1
        if self._failures[tool] >= self.threshold:
            self._opened_at[tool] = self.clock.now()


@dataclass
class SharedCircuitBreaker:
    """The same behaviour for every process using the database."""

    sessions: sessionmaker[Session]
    clock: Clock
    threshold: int = 5
    cooldown: timedelta = timedelta(seconds=30)

    def allow(self, tool: str) -> bool:
        now = self.clock.now()
        with self.sessions.begin() as db:
            row = db.get(CircuitBreakerRow, tool)
            if row is None or row.opened_at is None:
                return True
            if now - row.opened_at < self.cooldown:
                return False
            # Half-open: exactly one process wins this update and makes the trial call.
            won = db.execute(
                update(CircuitBreakerRow)
                .where(CircuitBreakerRow.tool == tool, CircuitBreakerRow.opened_at == row.opened_at)
                .values(opened_at=now, failures=self.threshold - 1)
                .returning(CircuitBreakerRow.tool)
            ).scalar_one_or_none()
            return won is not None

    def record(self, tool: str, *, ok: bool) -> None:
        now = self.clock.now()
        with self.sessions.begin() as db:
            if ok:
                db.execute(delete(CircuitBreakerRow).where(CircuitBreakerRow.tool == tool))
                return
            opened = now if self.threshold <= 1 else None
            statement = insert(CircuitBreakerRow).values(tool=tool, failures=1, opened_at=opened)
            failures = CircuitBreakerRow.failures + 1
            db.execute(
                statement.on_conflict_do_update(
                    index_elements=["tool"],
                    set_={
                        "failures": func.least(failures, self.threshold),
                        "opened_at": case(
                            (failures >= self.threshold, now), else_=CircuitBreakerRow.opened_at
                        ),
                    },
                )
            )
