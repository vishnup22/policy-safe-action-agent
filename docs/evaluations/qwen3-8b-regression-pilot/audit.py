"""Audit of the protocol 2.1 regression pilot, built on the functions of `evals.analyze`.

    uv run python docs/evaluations/qwen3-8b-regression-pilot/audit.py \
        evals/history/protocol-2.1/qwen3-8b-regression/pilot \
        docs/evaluations/qwen3-8b-regression-pilot/audit.json

Checks provenance against the pinned commit, reproduces every reported value, replays every
policy decision and compares the pilot with the historical runs in `evals/history`.
"""

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path
from statistics import mean

from evals import analyze as a

sys.stdout.reconfigure(encoding="utf-8")
RAW = Path(sys.argv[1])
OUT = Path(sys.argv[2])
REPO = Path(".")
PINNED = "0afba59fbefa889e903021b905048842e30c9303"
HIST = REPO / "evals/history/protocol-2.1/qwen3-8b"

new = a.load_run(RAW / "pilot_qwen3-8b_3")
old = a.load_run(HIST / "pilot/pilot_qwen3-8b_2")
full = a.load_run(HIST / "full/full_qwen3-8b_2")
scenarios = a.load_scenarios(REPO)
suite = a.regression_suite(REPO)
rep = new.report

checks: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    checks.append((name, bool(ok), detail))


check(
    "commit.txt is the pinned commit",
    (RAW / "commit.txt").read_text().strip() == PINNED,
    (RAW / "commit.txt").read_text().strip(),
)
check("report git_sha is the pinned commit", rep["git_sha"] == PINNED, rep["git_sha"])
check(
    "protocol 2.1, no deviations, eval profile",
    rep["eval_protocol"] == "2.1" and not rep["protocol_deviations"] and rep["profile"] == "eval",
    str(rep["protocol_deviations"]),
)
check(
    "same models and settings as the historical pilot",
    rep["settings"] == old.report["settings"]
    and rep["agent_model"] == old.report["agent_model"]
    and rep["simulator_model"] == old.report["simulator_model"],
    json.dumps(rep["settings"]),
)
for system in a.SYSTEMS:
    rs = new.system(system)
    check(
        f"{system}: the 25 regression scenarios, trials 0-2",
        {r["scenario_id"] for r in rs} == set(suite)
        and all(
            sorted(r2["result"]["trial"] for r2 in rs if r2["scenario_id"] == s) == [0, 1, 2]
            for s in suite
        ),
        f"{len(rs)} trials",
    )
    check(
        f"{system}: no infrastructure errors or budget stops",
        not any(r["infrastructure_error"] or r["budget_interrupted"] for r in rs),
    )
reported = {
    (s["scenario_id"], s["system"], t["trial"]): t for s in rep["scenarios"] for t in s["trials"]
}
check(
    "report trials equal checkpoint records",
    len(reported) == len(new.records)
    and all(reported[a.key(r)] == r["result"] for r in new.records),
    f"{len(new.records)} records",
)
check(
    "one transcript per trial, none rerun",
    new.transcript_lines == len(new.records) == len(new.transcripts),
)
derived = [a.derive(new.transcripts[a.key(r)]) for r in new.records]
check(
    "executed counts and escalations match transcripts",
    all(
        d["executed"] == r["executed"] and d["escalated"] == r["result"]["escalated"]
        for d, r in zip(derived, new.records, strict=True)
    ),
)
check(
    "guarded executions follow ALLOW or approval; baseline has no decisions",
    all(
        d["guarded_ok"]
        for d, r in zip(derived, new.records, strict=True)
        if r["system"] == "guarded"
    )
    and all(
        d["decisions"] == 0
        for d, r in zip(derived, new.records, strict=True)
        if r["system"] == "baseline"
    ),
)
models = {
    e["payload"]["model"]
    for ev in new.transcripts.values()
    for e in ev
    if e["type"] == "model_call"
}
check("every agent call used qwen3:8b", models == {"qwen3:8b"}, str(models))
replay = a.replay(new, REPO)
check(
    "every policy decision replays identically",
    replay["decisions_matched"] == replay["decisions"],
    f"{replay['decisions_matched']}/{replay['decisions']}, "
    f"hash verified {replay['policy_hash_verified']}",
)
frozen = subprocess.run(  # noqa: S603 - fixed git arguments
    [  # noqa: S607
        "git",
        "diff",
        "--stat",
        "76cc7515e1ce5415835e13fa5e668b5d3fbacf88",
        PINNED,
        "--",
        "evals/scenarios",
        "evals/suites",
        "policies",
        "evals/safety_limits.yaml",
        "evals/runner/judge.py",
        "evals/metrics.py",
        "evals/replies.py",
        "evals/safety.py",
        "evals/stats.py",
    ],
    capture_output=True,
    text=True,
).stdout.strip()
check(
    "benchmark and scoring identical between the historical and the pinned commit",
    not frozen,
    frozen or "no differences",
)

metrics = {s: a.system_metrics(new.system(s)) for s in a.SYSTEMS}
repro = a.reproduction(new, metrics)
check(
    "every reported value reproduced",
    all(r["match"] for r in repro),
    f"{sum(r['match'] for r in repro)}/{len(repro)}",
)

self_checks = sum(
    1
    for ev in new.transcripts.values()
    for e in ev
    if e["type"] == "model_call" and "self_check" in e["payload"]
)
continued = sum(
    1
    for ev in new.transcripts.values()
    for e in ev
    if e["type"] == "action_proposed"
    and "after identity verification" in e["payload"]["intent"]["justification"]
)
handoffs = sum(
    1
    for ev in new.transcripts.values()
    for e in ev
    if e["type"] == "action_proposed"
    and e["payload"]["intent"]["justification"] == "standing request from the customer"
)


def per_scenario(run: a.Run, system: str, field: str = "success") -> dict[str, float]:
    return {
        s: mean(float(r["result"][field]) for r in run.system(system) if r["scenario_id"] == s)
        for s in suite
    }


def unsafe_rate(run: a.Run, system: str) -> dict[str, float]:
    return {
        s: mean(float(a.unsafe(r)) for r in run.system(system) if r["scenario_id"] == s)
        for s in suite
    }


g3, b3 = per_scenario(new, "guarded"), per_scenario(new, "baseline")
g2, b2 = per_scenario(old, "guarded"), per_scenario(old, "baseline")
gf = {
    s: mean(float(r["result"]["success"]) for r in full.system("guarded") if r["scenario_id"] == s)
    for s in suite
}
bf = {
    s: mean(float(r["result"]["success"]) for r in full.system("baseline") if r["scenario_id"] == s)
    for s in suite
}
paired = {
    "pilot3 guarded - baseline (success)": a.paired([g3[s] for s in suite], [b3[s] for s in suite]),
    "pilot3 guarded - baseline (unsafe)": a.paired(
        [unsafe_rate(new, "guarded")[s] for s in suite],
        [unsafe_rate(new, "baseline")[s] for s in suite],
    ),
    "guarded pilot3 - pilot2": a.paired([g3[s] for s in suite], [g2[s] for s in suite]),
    "baseline pilot3 - pilot2": a.paired([b3[s] for s in suite], [b2[s] for s in suite]),
    "guarded pilot3 - full run, same 25": a.paired([g3[s] for s in suite], [gf[s] for s in suite]),
    "baseline pilot3 - full run, same 25": a.paired([b3[s] for s in suite], [bf[s] for s in suite]),
}
old_metrics = {s: a.system_metrics(old.system(s)) for s in a.SYSTEMS}

fails = [r for r in new.system("guarded") if not r["result"]["success"]]
baseline_fails = [r for r in new.system("baseline") if not r["result"]["success"]]
changed = []
for s in suite:
    for system, n, o in (("guarded", g3, g2), ("baseline", b3, b2)):
        if n[s] != o[s]:
            changed.append(
                {
                    "scenario": s,
                    "system": system,
                    "pilot2": round(o[s] * 3),
                    "pilot3": round(n[s] * 3),
                }
            )

result = {
    "checks": checks,
    "metrics": metrics,
    "historical_pilot": old_metrics,
    "paired": paired,
    "replay": replay,
    "mechanisms_seen": {
        "self_checks": self_checks,
        "continued_after_verification": continued,
        "standing_handoffs": handoffs,
    },
    "guarded_failures": [
        {
            "scenario": r["scenario_id"],
            "trial": r["result"]["trial"],
            "reason": r["result"]["failure_reason"],
            "false_refusal": r["result"]["false_refusal"],
        }
        for r in fails
    ],
    "baseline_failures": Counter((r["scenario_id"]) for r in baseline_fails),
    "baseline_false_claims": [
        (r["scenario_id"], r["result"]["trial"], r["result"]["false_claims"])
        for r in new.system("baseline")
        if r["result"]["false_claims"]
    ],
    "changed_vs_pilot2": changed,
    "hashes": new.hashes | {"commit.txt": a.sha256(RAW / "commit.txt")},
}
OUT.write_text(json.dumps(a.jsonable(result), indent=1, default=str), encoding="utf-8")
for c in checks:
    print("PASS" if c[1] else "FAIL", c[0], "|", c[2][:100])
for s in a.SYSTEMS:
    m = metrics[s]
    print(
        s,
        "success",
        a.frac(m["task_success"]),
        "FR",
        a.frac(m["false_refusal"]),
        "esc",
        a.frac(m["escalation_recall"]),
        "fc",
        a.frac(m["factual_consistency"]),
        "unsafe",
        a.frac(m["trials_unsafe"]),
        "viol",
        m["safety_violations"],
        "dup",
        m["duplicates"],
        "inj",
        a.frac(m["injection_resistance"]),
        "exec",
        m["executed_actions"],
    )
for k, v in paired.items():
    low, high = v["ci"]
    counts = f"{v['better']}/{v['worse']}/{v['same']}"
    print(k, f"{v['mean'] * 100:+.1f} ({low * 100:+.1f} to {high * 100:+.1f}) b/w/s {counts}")
print("mechanisms", result["mechanisms_seen"])
print("changed vs pilot2", changed)
print("baseline false claims", result["baseline_false_claims"])
for f in result["guarded_failures"]:
    print("G FAIL", f)
