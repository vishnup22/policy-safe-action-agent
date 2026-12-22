"""Export or load a deterministic world using caller-supplied seed and time."""

import argparse
from datetime import datetime
from pathlib import Path

from psa.seed import generate_world
from psa.seed.business import load_business_data
from psa.seed.loader import load_world, load_world_if_empty
from psa.store import make_engine, make_session_factory


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("export", "load"):
        child = sub.add_parser(name)
        child.add_argument("--seed", type=int, required=True)
        child.add_argument("--now", type=datetime.fromisoformat, required=True)
        if name == "export":
            child.add_argument("--out", type=Path, required=True)
        else:
            child.add_argument(
                "--if-empty", action="store_true", help="skip if customers already exist"
            )
    args = parser.parse_args()
    world = generate_world(args.seed, args.now)
    if args.command == "export":
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(world.model_dump_json(indent=2) + "\n", encoding="utf-8")
        print(
            f"Exported {len(world.customers)} customers, {len(world.orders)} orders to {args.out}"
        )
    else:
        engine = make_engine()
        try:
            with make_session_factory(engine).begin() as session:
                if args.if_empty and not load_world_if_empty(world, session):
                    print("Database already has customers; nothing loaded")
                    return
                if not args.if_empty:
                    load_world(world, session)
                load_business_data(world, session, seed=args.seed, now=args.now)
            print(f"Loaded {len(world.customers)} customers and {len(world.orders)} orders")
        finally:
            engine.dispose()


if __name__ == "__main__":
    main()
