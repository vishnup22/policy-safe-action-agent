"""One tenant can't read, change or write another tenant's rows, whatever the query says."""

from __future__ import annotations

import secrets

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from psa.store import Base, CommerceRepo, EventLog, tenant_sessions
from psa.store.db import APP_ROLE
from psa.store.models import CustomerRow, EventRow, OrderRow
from psa.store.platform import TenantRow
from tests.agent.conftest import Shop, sessions  # noqa: F401
from tests.policy.helpers import NOW

pytestmark = pytest.mark.db
SHARED = {"circuit_breakers", "rate_limits"}


@pytest.fixture
def pair(sessions: sessionmaker[Session]) -> tuple[Shop, Shop]:  # noqa: F811
    a, b = (tenant_sessions(sessions, f"t_{secrets.token_hex(4)}") for _ in range(2))
    return Shop(a), Shop(b)


def test_reads_are_isolated(pair: tuple[Shop, Shop]) -> None:
    a, b = pair
    order = a.order()
    with a.sessions() as db:
        assert db.scalar(select(func.count()).select_from(CustomerRow)) == 2
        assert CommerceRepo(db).get_order(order) is not None
    with b.sessions() as db:
        assert db.scalar(select(func.count()).select_from(OrderRow)) == 0
        assert CommerceRepo(db).get_order(order) is None
        assert db.execute(text("SELECT count(*) FROM order_items")).scalar() == 0


def test_writes_are_isolated(pair: tuple[Shop, Shop]) -> None:
    a, b = pair
    order = a.order()
    with b.sessions.begin() as db:
        done = db.execute(
            update(OrderRow)
            .where(OrderRow.order_id == order)
            .values(notes="x")
            .returning(OrderRow.order_id)
        ).all()
        assert done == []
    with pytest.raises(DBAPIError, match="row-level security"), b.sessions.begin() as db:
        db.execute(update(CustomerRow).values(tenant_id="someone_else"))


def test_the_event_log_is_append_only_for_the_app(pair: tuple[Shop, Shop]) -> None:
    a, _ = pair
    with a.sessions.begin() as db:
        conversation = EventLog(db).start_conversation(at=NOW)
    with pytest.raises(DBAPIError), a.sessions.begin() as db:
        db.execute(update(EventRow).where(EventRow.conversation_id == conversation).values(seq=9))


def test_a_transaction_without_a_tenant_sees_nothing(
    sessions: sessionmaker[Session],  # noqa: F811
) -> None:
    Shop(sessions)
    with sessions() as db:
        db.execute(text(f"SET LOCAL ROLE {APP_ROLE}"))
        assert db.scalar(select(func.count()).select_from(CustomerRow)) == 0
        assert db.scalar(select(func.count()).select_from(TenantRow)) == 0
    with pytest.raises(ValueError, match="tenant"):
        tenant_sessions(sessions, "")


def test_the_role_does_not_leak_into_the_next_transaction(
    sessions: sessionmaker[Session],  # noqa: F811
) -> None:
    with tenant_sessions(sessions, "t_x")() as db:
        assert db.scalar(text("SELECT current_user")) == APP_ROLE
    with sessions() as db:
        assert db.scalar(text("SELECT current_user")) != APP_ROLE


def test_every_table_with_tenant_data_is_protected(
    sessions: sessionmaker[Session],  # noqa: F811
) -> None:
    with sessions() as db:
        protected = set(
            db.scalars(
                text(
                    "SELECT tablename FROM pg_policies WHERE schemaname = current_schema() "
                    "AND policyname = 'tenant_isolation'"
                )
            )
        )
    assert protected == set(Base.metadata.tables) - SHARED
