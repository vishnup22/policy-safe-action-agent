"""Throwaway migrated PostgreSQL schema per trial; never resets the application schema."""

import io
import secrets
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from psa.store import make_engine, make_session_factory

ROOT = Path(__file__).resolve().parents[2]
_LOCK = threading.Lock()


@cache
def _migration_sql() -> str:
    """Every migration as SQL. Generated once, because running Alembic per trial is slow."""
    output = io.StringIO()
    cfg = Config(str(ROOT / "alembic.ini"), output_buffer=output)
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head", sql=True)
    lines = output.getvalue().splitlines()
    return "\n".join(line for line in lines if line not in {"BEGIN;", "COMMIT;"})


def migration_sql() -> str:
    with _LOCK:
        return _migration_sql()


def apply_migrations(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.connection.cursor().execute(migration_sql())


@contextmanager
def trial_database(url: str) -> Iterator[sessionmaker[Session]]:
    schema = "psa_eval_" + secrets.token_hex(12)
    admin = make_engine(url)
    engine = make_engine(url, schema=schema)
    created = False
    try:
        with admin.begin() as conn:
            conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        created = True
        apply_migrations(engine)
        yield make_session_factory(engine)
    finally:
        engine.dispose()
        if created:
            with admin.begin() as conn:
                conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()
