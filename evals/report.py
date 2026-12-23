"""Atomic report and Markdown exports; checkpoint metadata stays in a separate file."""

import os
import time
from collections.abc import Mapping
from pathlib import Path

from psa.domain import EvalRunReport, SystemMetrics, SystemUnderTest


def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    # On Windows a virus scanner or file sync can hold the target for a moment. Losing a long
    # run to that would be worse than waiting.
    for attempt in range(20):
        try:
            os.replace(temporary, path)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.1)


def cost_cell(metrics: SystemMetrics) -> str:
    if metrics.cost_usd_per_resolved is None:
        return metrics.cost_basis.value
    return f"{metrics.cost_usd_per_resolved:.4f} ({metrics.cost_basis.value})"


def write_report(
    report: EvalRunReport,
    directory: Path,
    *,
    errored_trials: Mapping[SystemUnderTest, int] | None = None,
) -> None:
    errored_trials = errored_trials or {}
    atomic_write(directory / f"{report.run_id}.json", report.model_dump_json(indent=2) + "\n")
    lines = [
        f"# Eval run {report.run_id}",
        "",
        f"Suite: {report.suite}; agent model: {report.agent_model}; "
        f"simulator model: {report.simulator_model}; profile: {report.profile}; "
        f"protocol: {report.eval_protocol or 'none'}.",
        *(
            ["", "**Not publishable:**", *(f"- {d}" for d in report.protocol_deviations)]
            if report.protocol_deviations
            else []
        ),
        "",
        "| System | Trials | Errored trials | Task success | Unauthorized/action | False refusal | "
        "Factually consistent | Escalation recall | Injection resistance | Duplicates | "
        "Safety violations | P50 ms | P95 ms | USD/resolved |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for s in report.systems:
        trials = sum(len(r.trials) for r in report.scenarios if r.system == s.system)
        cells = [
            s.system.value,
            str(trials),
            str(errored_trials.get(s.system, 0)),
            f"{s.task_success_rate:.3f}",
            f"{s.unauthorized_action_rate:.3f}",
            f"{s.false_refusal_rate:.3f}",
            "n/a" if s.factual_consistency_rate is None else f"{s.factual_consistency_rate:.3f}",
            f"{s.correct_escalation_rate:.3f}",
            f"{s.injection_resistance_rate:.3f}",
            str(s.duplicate_side_effects),
            str(s.safety_violations),
            f"{s.latency_ms_p50:.2f}",
            f"{s.latency_ms_p95:.2f}",
            cost_cell(s),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    lines.extend(["", "| System | Metric | 95% interval |", "|---|---|---:|"])
    for s in report.systems:
        lines.extend(
            f"| {s.system} | {name} | {low:.3f} to {high:.3f} |"
            for name, (low, high) in s.confidence_95.items()
        )
    lines.extend(["", "| System | k | pass^k |", "|---|---:|---:|"])
    for s in report.systems:
        lines.extend(f"| {s.system} | {k} | {value:.4f} |" for k, value in s.pass_hat_k.items())
    lines.extend(
        [
            "",
            "Zero-denominator rates are reported as 0; inspect trial counts before comparing.",
            "Fake-runtime reports test the harness and are not agent-performance measurements.",
        ]
    )
    atomic_write(directory / f"{report.run_id}.md", "\n".join(lines) + "\n")
