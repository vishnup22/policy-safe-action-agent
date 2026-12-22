"""Encrypted conversations, erasure and retention."""

from __future__ import annotations

from datetime import timedelta

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from psa.clock import SimulatedClock
from psa.domain import EventType
from psa.privacy import ErasureBlockedError, erase_customer, forget_old_conversations
from psa.seed import generate_world
from psa.seed.loader import load_world
from psa.store import EventLog, make_session_factory
from psa.store.models import (
    ApprovalRow,
    ApprovalStatus,
    ConversationRow,
    CustomerRow,
    EventRow,
    OrderRow,
)
from psa.store.vault import Vault
from tests.policy.helpers import NOW
from tests.store.conftest import SchemaFactory

pytestmark = pytest.mark.db
SECRET_TEXT = "my name is Test Person"


@pytest.fixture
def keys() -> list[str]:
    return [Fernet.generate_key().decode() for _ in range(2)]


@pytest.fixture
def engine(schemas: SchemaFactory) -> Engine:
    return schemas.create()


@pytest.fixture
def sealed(engine: Engine, keys: list[str]) -> sessionmaker[Session]:
    return make_session_factory(engine, Vault.from_keys(keys[0]))


def talk(sessions: sessionmaker[Session], customer: str | None = None) -> str:
    with sessions.begin() as db:
        log = EventLog(db)
        conversation = log.start_conversation(at=NOW, customer_id=customer)
        event = log.append(
            conversation, EventType.USER_MESSAGE, at=NOW, payload={"text": SECRET_TEXT}
        )
        assert event.payload == {"text": SECRET_TEXT}
    return conversation


def messages(sessions: sessionmaker[Session], conversation: str) -> list[object]:
    with sessions() as db:
        return [
            e.payload for e in EventLog(db).read(conversation) if e.type is EventType.USER_MESSAGE
        ]


def test_text_is_encrypted_at_rest_and_readable_through_the_log(
    sealed: sessionmaker[Session],
) -> None:
    conversation = talk(sealed)
    assert messages(sealed, conversation) == [{"text": SECRET_TEXT}]
    with sealed() as db:
        stored = db.scalars(select(EventRow.payload)).all()
    assert SECRET_TEXT not in str(stored)


def test_keys_can_be_rotated(
    engine: Engine, sealed: sessionmaker[Session], keys: list[str]
) -> None:
    conversation = talk(sealed)
    rotated = make_session_factory(engine, Vault.from_keys(f"{keys[1]},{keys[0]}"))
    assert messages(rotated, conversation) == [{"text": SECRET_TEXT}]


def test_reading_without_the_key_fails_loudly(
    engine: Engine, sealed: sessionmaker[Session]
) -> None:
    conversation = talk(sealed)
    with pytest.raises(RuntimeError, match="PSA_DATA_KEY"):
        messages(make_session_factory(engine), conversation)


def test_erasing_a_customer_leaves_amounts_and_removes_the_person(
    sealed: sessionmaker[Session],
) -> None:
    clock = SimulatedClock(NOW)
    world = generate_world(42, NOW)
    order = world.orders[0]
    customer = next(c for c in world.customers if c.customer_id == order.customer_id)
    other = next(c for c in world.customers if c.customer_id != order.customer_id)
    with sealed.begin() as db:
        load_world(world, db)
    mine, theirs = talk(sealed, customer.customer_id), talk(sealed, other.customer_id)
    with sealed.begin() as db:
        result = erase_customer(db, clock, customer.customer_id)
        assert erase_customer(db, clock, customer.customer_id) == result  # harmless to repeat
    assert (result.conversations, result.readable_messages) == (1, 0)
    assert messages(sealed, mine) == [{"text": "[erased]", "erased": True}]
    assert messages(sealed, theirs) == [{"text": SECRET_TEXT}]
    with sealed() as db:
        row, kept = (
            db.get_one(CustomerRow, customer.customer_id),
            db.get_one(OrderRow, order.order_id),
        )
    assert customer.email not in row.email
    assert kept.shipping_address["line1"] == "erased"
    assert kept.amount_paid_cents == order.amount_paid_cents


def test_unencrypted_messages_are_reported(engine: Engine, sealed: sessionmaker[Session]) -> None:
    world = generate_world(42, NOW)
    customer = world.customers[0].customer_id
    plain = make_session_factory(engine)
    with plain.begin() as db:
        load_world(world, db)
    talk(plain, customer)
    with sealed.begin() as db:
        assert erase_customer(db, SimulatedClock(NOW), customer).readable_messages == 1


def test_open_approvals_block_erasure(sealed: sessionmaker[Session]) -> None:
    world = generate_world(42, NOW)
    customer = world.customers[0].customer_id
    with sealed.begin() as db:
        load_world(world, db)
    conversation = talk(sealed, customer)
    with sealed.begin() as db:
        db.add(
            ApprovalRow(
                approval_id="apr_1",
                conversation_id=conversation,
                intent_id="int_1",
                intent={},
                decision={},
                status=ApprovalStatus.PENDING,
                requested_at=NOW,
            )
        )
    with sealed.begin() as db, pytest.raises(ErasureBlockedError):
        erase_customer(db, SimulatedClock(NOW), customer)


def test_old_conversations_are_forgotten(sealed: sessionmaker[Session]) -> None:
    clock = SimulatedClock(NOW)
    old = talk(sealed)
    clock.advance(timedelta(days=30))
    with sealed.begin() as db:
        assert forget_old_conversations(db, clock, days=31) == 0
        assert forget_old_conversations(db, clock, days=30) == 1
    assert messages(sealed, old) == [{"text": "[erased]", "erased": True}]
    with sealed() as db:
        assert db.get(ConversationRow, old) is not None
