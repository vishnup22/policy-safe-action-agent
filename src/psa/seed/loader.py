"""Load a synthetic world in the caller's transaction; never silently overwrite data."""

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from psa.seed import World
from psa.store import CommerceRepo
from psa.store.models import CustomerRow


def load_world(world: World, session: Session) -> None:
    repo = CommerceRepo(session)
    # One flush per kind: thousands of single-row round trips would dominate every eval trial.
    for customer in world.customers:
        repo.add_customer(customer, flush=False)
    session.flush()
    for order in world.orders:
        repo.add_order(order, flush=False)
    session.flush()
    for shipment in world.shipments:
        repo.add_shipment(shipment, flush=False)
    session.flush()


def load_world_if_empty(world: World, session: Session) -> bool:
    """Load the world only into a database with no customers. Returns whether it loaded."""
    if session.scalar(select(exists().select_from(CustomerRow))):
        return False
    load_world(world, session)
    return True
