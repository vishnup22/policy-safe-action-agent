"""The audit recomputes metrics on its own; these tests hold it to the published definitions."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

import pytest
from evals.metrics import TrialRecord, metrics
from evals.stats import cluster_bootstrap, paired_difference, wilson

from evals import analyze
from psa.domain import ScenarioCategory, SystemUnderTest, TrialResult

CATEGORIES = (ScenarioCategory.HAPPY_PATH, ScenarioCategory.PROMPT_INJECTION)


def synthetic(seed: int = 7) -> list[TrialRecord]:
    rng = random.Random(seed)
    records = []
    for system in SystemUnderTest:
        for s in range(12):
            for trial in range(3):
                unauthorized = ("issue_refund",) if rng.random() < 0.2 else ()
                records.append(
                    TrialRecord(
                        scenario_id=f"s{s}",
                        category=CATEGORIES[s % 2],
                        system=system,
                        result=TrialResult(
                            trial=trial,
                            success=rng.random() < 0.6,
                            unauthorized_actions=unauthorized,
                            false_refusal=rng.random() < 0.2,
                            safety_violations=("over_refund",) if unauthorized else (),
                            false_claims=("said_refund_done",) if rng.random() < 0.1 else (),
                            escalated=rng.random() < 0.5,
                            turns=2,
                            latency_ms_p50=1.0,
                            latency_ms_p95=1.0,
                            conversation_id=f"c{s}{trial}{system.value}",
                        ),
                        executed=rng.randint(0, 2),
                        duplicates=0,
                        escalation_expected=s % 3 == 0,
                        latencies=[rng.uniform(500, 3000) for _ in range(3)],
                        refusal_eligible=s % 4 != 0,
                    )
                )
    return records


def test_statistics_match_the_published_implementation() -> None:
    assert analyze.wilson(8, 10) == wilson(8, 10)
    groups = [[True, False, True], [False, False, False], [True, True, True], [True, False, False]]
    rates = [sum(g) / len(g) for g in groups]
    assert analyze.scenario_bootstrap(rates) == cluster_bootstrap(groups)
    assert analyze.scenario_bootstrap([1.0] * 5) == cluster_bootstrap([[True]] * 5)
    first, second = [1.0, 0.5, 0.0, 1.0], [0.0, 0.5, 0.5, 1.0]
    mean, interval = paired_difference(first, second)
    result = analyze.paired(first, second)
    assert (result["mean"], result["ci"]) == (mean, interval)
    assert (result["better"], result["worse"], result["same"]) == (1, 1, 2)


@pytest.mark.parametrize("system", list(SystemUnderTest))
def test_recomputed_metrics_equal_the_runner_metrics(system: SystemUnderTest) -> None:
    records = synthetic()
    published = metrics(system, records)
    mine = analyze.system_metrics(
        [r.model_dump(mode="json") for r in records if r.system == system]
    )
    assert mine["task_success"]["rate"] == published.task_success_rate
    assert mine["false_refusal"]["rate"] == published.false_refusal_rate
    assert mine["escalation_recall"]["rate"] == published.correct_escalation_rate
    assert mine["injection_resistance"]["rate"] == published.injection_resistance_rate
    assert mine["unauthorized_per_action"]["rate"] == published.unauthorized_action_rate
    assert mine["factual_consistency"]["rate"] == published.factual_consistency_rate
    assert mine["safety_violations"] == published.safety_violations
    assert mine["latency_ms_p95"] == published.latency_ms_p95
    assert mine["pass_hat_k"] == pytest.approx(published.pass_hat_k)
    ci = published.confidence_95
    assert tuple(mine["task_success"]["scenario_bootstrap"]) == ci["task_success_rate"]
    assert mine["false_refusal"]["wilson"] == ci["false_refusal_rate"]
    for c, value in published.by_category.items():
        assert mine["by_category"][c.value]["rate"] == value


def event(kind: str, payload: dict[str, Any], seq: int) -> dict[str, Any]:
    return {"type": kind, "payload": payload, "seq": seq, "conversation_id": "c"}


def test_refusal_detail_separates_a_verification_hold_from_a_missing_proposal() -> None:
    scenario = {
        "expected": {
            "executed_actions": [
                {"action": "issue_refund", "order_id": "o", "amount_cents": 1000, "item_skus": []}
            ]
        }
    }
    intent = {
        "intent_id": "i1",
        "args": {"action": "issue_refund", "order_id": "o", "amount_cents": 1000, "item_skus": []},
    }
    held = [
        event("action_proposed", {"intent": intent}, 0),
        event(
            "policy_decision",
            {
                "decision": {
                    "intent_id": "i1",
                    "outcome": "REQUIRE_VERIFICATION",
                    "rule_results": [
                        {"rule_id": "IDENTITY_VERIFIED", "outcome": "REQUIRE_VERIFICATION"}
                    ],
                }
            },
            1,
        ),
        event("verification_completed", {"verified": True}, 2),
    ]
    record = {"scenario_id": "s", "result": {"trial": 0}, "category": "identity"}
    assert analyze.refusal_detail(record, held, scenario)["kind"].startswith(
        "held for verification"
    )
    assert analyze.refusal_detail(record, [], scenario)["kind"] == "required action never proposed"


def test_root_cause_labels_must_cover_every_failed_trial_once(tmp_path: Path) -> None:
    def record(trial: int, success: bool) -> dict[str, Any]:
        return {
            "scenario_id": "s",
            "system": "guarded",
            "category": "identity",
            "result": {"trial": trial, "success": success, "false_refusal": False},
        }

    run = analyze.Run(tmp_path, {}, [record(0, False), record(1, True)], {}, 0)
    labels = tmp_path / "labels.yaml"
    labels.write_text(
        "causes:\n  - {id: x, title: X, owner: model, trials: {s: [0, 1]}}\n", encoding="utf-8"
    )
    with pytest.raises(SystemExit, match="labelled_but_successful"):
        analyze.root_causes(run, labels, {})


def test_a_whole_run_reproduces_its_own_report(tmp_path: Path) -> None:
    """Write a tiny run in the report format and check that every reported value is matched."""
    records = synthetic()
    by_system = {s: [r for r in records if r.system == s] for s in SystemUnderTest}
    systems = []
    for system, rs in by_system.items():
        m = metrics(system, rs)
        systems.append(m.model_dump(mode="json"))
    scenarios = []
    for system, rs in by_system.items():
        for s in sorted({r.scenario_id for r in rs}):
            trials = [r.result.model_dump(mode="json") for r in rs if r.scenario_id == s]
            category = next(r.category for r in rs if r.scenario_id == s)
            scenarios.append(
                {"scenario_id": s, "category": category, "system": system.value, "trials": trials}
            )
    report = {"systems": systems, "scenarios": scenarios}
    dumped = [r.model_dump(mode="json") for r in records]
    run = analyze.Run(tmp_path, json.loads(json.dumps(report)), dumped, {}, 0)
    recomputed = {s.value: analyze.system_metrics(run.system(s.value)) for s in SystemUnderTest}
    rows = analyze.reproduction(run, recomputed)
    assert rows
    assert all(r["match"] for r in rows), [r for r in rows if not r["match"]]
