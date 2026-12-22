"""Background worker: `uv run python -m psa.scheduler [--once] [--interval 5]`.

For every active tenant it sends due follow-ups and finishes interrupted external actions.
Any number of workers can run: rows are claimed with SKIP LOCKED.
"""

import argparse
import time

from psa.scheduler.worker import Worker
from psa.tracing import configure_tracing


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="do what is due, then exit")
    parser.add_argument("--interval", type=float, default=5.0, help="seconds between polls")
    args = parser.parse_args()
    configure_tracing("psa-scheduler")
    worker = Worker.from_env()
    while True:
        for line in worker.run_once():
            print(line, flush=True)
        if args.once:
            return
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
