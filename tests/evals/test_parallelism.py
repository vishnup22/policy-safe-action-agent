"""The budget lock guards only accounting, so `--workers N` overlaps model calls."""

import threading
import time
from pathlib import Path

import pytest
from evals.runner.core import Budget, run_suite
from evals.runner.fake import EchoRuntime, StopSimulator
from tests.evals.test_runner import ROOT, scenario

from psa.domain import SystemUnderTest
from psa.runtime.ports import TurnResult

TURN_SECONDS = 0.4


class Concurrency:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.active = 0
        self.peak = 0

    def __enter__(self) -> None:
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)

    def __exit__(self, *_: object) -> None:
        with self.lock:
            self.active -= 1


def test_admitted_turns_run_concurrently() -> None:
    budget = Budget(10)
    seen = Concurrency()
    barrier = threading.Barrier(4, timeout=5)

    def worker() -> None:
        assert budget.admit()
        with budget.turn() as meter, seen:
            barrier.wait()
            meter.cost = 0.5

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert seen.peak == 4
    assert budget.spent == pytest.approx(2.0)
    assert budget.in_flight == 0


def test_overshoot_is_at_most_one_turn_per_worker() -> None:
    budget = Budget(1.0)
    admitted = [budget.admit() for _ in range(3)]
    assert admitted == [True, True, True]  # nothing known about turn cost yet
    for _ in admitted:
        with budget.turn() as meter:
            meter.cost = 0.6
    assert budget.spent == pytest.approx(1.8)  # at most maximum + one turn per worker
    assert budget.exhausted()
    assert not budget.admit()


def test_known_turn_cost_limits_admission() -> None:
    budget = Budget(1.0)
    assert budget.admit()
    with budget.turn() as meter:
        meter.cost = 0.3
    # spent 0.3, largest turn 0.3: committed cost runs 0.3, 0.6, 0.9 and then 1.2.
    assert [budget.admit() for _ in range(4)] == [True, True, True, False]


def test_call_and_token_limits_stop_unpriced_models() -> None:
    for budget in (Budget(10, max_calls=2), Budget(10, max_tokens=50)):
        assert budget.admit()
        with budget.turn() as meter:
            meter.calls, meter.tokens = 2, 50  # cost stays 0: the model is unpriced
        assert budget.exhausted()
        assert not budget.admit()
        assert budget.spent == 0


def test_failed_turn_still_releases_its_slot() -> None:
    budget = Budget(1.0)
    assert budget.admit()
    with pytest.raises(RuntimeError), budget.turn():
        raise RuntimeError("model server down")
    assert budget.in_flight == 0


@pytest.mark.db
def test_four_workers_overlap_runtime_turns(tmp_path: Path) -> None:
    from tests.store.conftest import _reachable

    from psa.store import database_url

    if not _reachable(database_url()):
        pytest.skip("Postgres unavailable")
    seen = Concurrency()

    class SlowRuntime(EchoRuntime):
        def handle_user_message(self, conversation_id: str, text: str) -> TurnResult:
            with seen:
                time.sleep(TURN_SECONDS)
            return super().handle_user_message(conversation_id, text)

    started = time.perf_counter()
    report = run_suite(
        [scenario()],
        systems=[SystemUnderTest.BASELINE, SystemUnderTest.GUARDED],
        trials=2,
        runtime_factory=SlowRuntime,
        simulator_factory=StopSimulator,
        url=database_url(),
        policies_dir=ROOT / "policies",
        reports_dir=tmp_path,
        suite="test",
        run_id="run_parallel",
        workers=4,
    )
    elapsed = time.perf_counter() - started
    assert sum(len(row.trials) for row in report.scenarios) == 4
    assert seen.peak > 1, "runtime turns were serialised"
    assert seen.peak <= 4
    assert elapsed < 4 * TURN_SECONDS + 30  # sanity bound; overlap is asserted by the peak
