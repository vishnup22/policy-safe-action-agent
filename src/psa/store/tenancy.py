"""Tenant isolation enforced by Postgres row-level security.

A tenant-scoped session factory switches every transaction to the unprivileged `psa_app` role
and names the tenant. The row policies created in migration 0004 then hide every other
tenant's rows and reject writes for them, so a missing WHERE clause can't leak data. A
transaction that names no tenant sees nothing.

Factories without a tenant connect as the migration owner. Use them only for sign-in, tenant
administration and the eval harness.
"""

from __future__ import annotations

from sqlalchemy import Connection, event, text
from sqlalchemy.orm import Session, SessionTransaction, sessionmaker

from psa.store.db import APP_ROLE

_ENTER = text("SELECT set_config('role', :role, true), set_config('psa.tenant', :tenant, true)")


def tenant_sessions(sessions: sessionmaker[Session], tenant_id: str) -> sessionmaker[Session]:
    """A factory like `sessions` whose transactions can only touch `tenant_id`."""
    if not tenant_id:
        raise ValueError("a tenant id is required")
    scoped = sessionmaker(**sessions.kw)

    def enter(_: Session, transaction: SessionTransaction, connection: Connection) -> None:
        if not transaction.nested:
            connection.execute(_ENTER, {"role": APP_ROLE, "tenant": tenant_id})

    event.listen(scoped, "after_begin", enter)
    return scoped
