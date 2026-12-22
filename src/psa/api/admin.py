"""Set up businesses and their first administrator from the command line.

    uv run python -m psa.api.admin tenant acme "Acme Ltd"
    uv run python -m psa.api.admin operator lee --role admin --tenant acme

The password is asked for, or read from OPERATOR_PASSWORD. Later operators can be added in the
console. For company sign-in, pass --subject with the identity provider's subject instead.
"""

from __future__ import annotations

import argparse
import getpass
import os

from sqlalchemy.exc import IntegrityError

from psa.api.auth import create_operator
from psa.clock import SystemClock
from psa.store import make_engine, make_session_factory
from psa.store.db import DEFAULT_TENANT
from psa.store.platform import Autonomy, OperatorRole, TenantRow, TenantStatus


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    tenant = commands.add_parser("tenant", help="add a business; its autonomy starts off")
    tenant.add_argument("tenant_id")
    tenant.add_argument("name")
    operator = commands.add_parser("operator", help="add a person")
    operator.add_argument("username")
    operator.add_argument("--role", type=OperatorRole, choices=list(OperatorRole), required=True)
    operator.add_argument("--tenant", default=DEFAULT_TENANT)
    operator.add_argument("--subject", help="OIDC subject; no password is set")
    args = parser.parse_args(argv)

    clock = SystemClock()
    engine = make_engine()
    try:
        with make_session_factory(engine).begin() as db:
            if args.command == "tenant":
                db.add(
                    TenantRow(
                        tenant_id=args.tenant_id,
                        name=args.name,
                        status=TenantStatus.ACTIVE,
                        autonomy=Autonomy.OFF,
                        policies={},
                        settings={},
                        created_at=clock.now(),
                    )
                )
                db.flush()
                print(f"Added {args.tenant_id}")
                return
            if db.get(TenantRow, args.tenant) is None:
                raise SystemExit(f"there is no tenant {args.tenant!r}")
            password = None
            if not args.subject:
                password = os.environ.get("OPERATOR_PASSWORD") or getpass.getpass("Password: ")
            row = create_operator(
                db,
                clock,
                args.username,
                args.role,
                password=password,
                external_subject=args.subject,
                tenant_id=args.tenant,
            )
            print(f"Added {row.username} ({row.role.value}) to {args.tenant}")
    except IntegrityError:
        raise SystemExit("that name is already taken") from None
    except ValueError as error:
        raise SystemExit(str(error)) from None
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
