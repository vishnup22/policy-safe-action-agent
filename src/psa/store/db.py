"""Database engine/session helpers and the declarative base."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Engine, Enum, MetaData, String, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

if TYPE_CHECKING:
    from psa.store.vault import Vault

DEFAULT_DATABASE_URL = "postgresql+psycopg://psa:psa@localhost:5433/psa"

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


TS = DateTime(timezone=True)
APP_ROLE = "psa_app"
DEFAULT_TENANT = "default"
CURRENT_TENANT = text(
    "COALESCE(NULLIF(current_setting('psa.tenant'::text, true), ''::text), 'default'::text)"
)


class TenantScoped:
    """A table whose rows belong to one tenant. Postgres fills and enforces the column."""

    tenant_id: Mapped[str] = mapped_column(String(64), server_default=CURRENT_TENANT)


def enum_column[E: StrEnum](enum: type[E], name: str) -> Enum:
    """Stored as a string with a CHECK constraint."""
    return Enum(
        enum,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=32,
        values_callable=lambda members: [m.value for m in members],
        validate_strings=True,
    )


def database_url() -> str:
    return os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)


def make_engine(url: str | None = None, *, schema: str | None = None, **kwargs: object) -> Engine:
    """Create an engine. `schema` pins search_path (used by tests for isolation)."""
    connect_args: dict[str, object] = {}
    if schema is not None:
        connect_args["options"] = f"-csearch_path={schema}"
    return create_engine(
        url or database_url(), pool_pre_ping=True, connect_args=connect_args, **kwargs
    )


def make_session_factory(engine: Engine, vault: Vault | None = None) -> sessionmaker[Session]:
    """With a vault, what people write is encrypted in the event log."""
    return sessionmaker(bind=engine, expire_on_commit=False, info={"vault": vault})


@contextmanager
def transaction(factory: sessionmaker[Session]) -> Iterator[Session]:
    """One unit of work: commit on success, roll back on any exception."""
    with factory() as session, session.begin():
        yield session
