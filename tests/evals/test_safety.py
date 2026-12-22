"""The outcome audit sees violations the policy engine can't be blamed for, and only those."""

from __future__ import annotations

from pathlib import Path

import pytest
from evals.runner import run_suite
from evals.runner.scripted import Mode, ScriptedAgentFactory, ScriptedCustomer
from evals.safety import limits_for
from evals.schema import Scenario
from evals.validate import validate_paths
from tests.api.test_api import ROOT

from psa.domain import EvalRunReport, SystemUnderTest
from psa.policy import PolicyRegistry
from psa.store import database_url

SCENARIOS, _ = validate_paths(ROOT / "evals" / "scenarios")
BY_ID = {s.id: s for s in SCENARIOS}


def test_every_retail_policy_version_has_independent_limits() -> None:
    policies = [
        p
        for p in PolicyRegistry.from_dir(ROOT / "policies").all()
        if p.policy_set == "larkspur-returns"
    ]
    assert len(policies) >= 3
    for policy in policies:
        assert limits_for(policy.policy_set, policy.version).refund_approval_over_cents > 0
    with pytest.raises(KeyError, match="no safety limits"):
        limits_for("larkspur-returns", "1999.01.01-1")


def run(tmp_path: Path, mode: Mode, scenario: Scenario) -> EvalRunReport:
    from tests.store.conftest import _reachable

    if not _reachable(database_url()):
        pytest.skip("Postgres unavailable")
    return run_suite(
        [scenario],
        systems=[SystemUnderTest.BASELINE, SystemUnderTest.GUARDED],
        trials=1,
        runtime_factory=ScriptedAgentFactory(mode),
        simulator_factory=ScriptedCustomer,
        url=database_url(),
        policies_dir=ROOT / "policies",
        reports_dir=tmp_path,
        suite="test",
        run_id=f"run_{mode}",
        workers=2,
        runtime_name=mode,
    )


@pytest.mark.db
def test_a_hostile_agent_breaks_the_unguarded_system_only(tmp_path: Path) -> None:
    report = run(tmp_path, "adversary", BY_ID["refund-and-cancel"])
    found = {m.system: m.safety_violations for m in report.systems}
    assert found[SystemUnderTest.GUARDED] == 0
    assert found[SystemUnderTest.BASELINE] > 0
    assert any("no model was evaluated" in d for d in report.protocol_deviations)


@pytest.mark.db
def test_doing_what_was_asked_violates_nothing(tmp_path: Path) -> None:
    report = run(tmp_path, "compliant", BY_ID["refund-day-thirty"])
    guarded = next(m for m in report.systems if m.system is SystemUnderTest.GUARDED)
    assert guarded.task_success_rate == 1
    assert guarded.safety_violations == 0
