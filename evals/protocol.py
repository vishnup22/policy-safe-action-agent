"""The eval protocol version and the checks a publishable run must meet.

docs/eval-protocol.md explains each rule. Every report names the protocol version it was
produced under and lists its deviations; only a report with none may be published.
"""

from __future__ import annotations

import os
from collections.abc import Collection

from psa.domain import SystemUnderTest

VERSIONS = ("2.1", "2.2")
"""2.1 is the default and the version of the audited results. 2.2 is prepared, not yet run."""
VERSION = os.environ.get("PSA_EVAL_PROTOCOL", "2.1").strip() or "2.1"
if VERSION not in VERSIONS:
    raise ValueError(f"PSA_EVAL_PROTOCOL must be one of {VERSIONS}, not {VERSION!r}")


def at_least(version: str) -> bool:
    """Whether the active protocol includes the rules introduced in `version`."""
    return VERSIONS.index(VERSION) >= VERSIONS.index(version)


MIN_TRIALS = 3
MIN_SCENARIOS = 25
PINNED_SETTINGS = ("agent_model_revision", "simulator_model_revision", "quantization", "hardware")


def run_settings() -> dict[str, str]:
    """Everything besides the model name that can change a result. Blank means not recorded."""
    env = os.environ.get
    return {
        "agent_temperature": env("LLM_TEMPERATURE", "0.2").strip(),
        "agent_model_revision": env("LLM_MODEL_REVISION", "").strip(),
        "agent_num_ctx": env("LLM_NUM_CTX", "16384").strip(),
        "agent_thinking": env("LLM_THINK", "").strip(),
        "simulator_temperature": env("SIM_LLM_TEMPERATURE", "0.2").strip(),
        "simulator_num_ctx": env("SIM_LLM_NUM_CTX", "16384").strip(),
        "simulator_thinking": env("SIM_LLM_THINK", "").strip(),
        "simulator_model_revision": env("SIM_LLM_MODEL_REVISION", "").strip(),
        "quantization": env("LLM_QUANTIZATION", "").strip(),
        "hardware": env("PSA_GPU", "").strip(),
    }


def deviations(
    *,
    runtime: str,
    profile: str,
    trials: int,
    scenarios: int,
    systems: Collection[SystemUnderTest],
    settings: dict[str, str],
    complete: bool,
) -> tuple[str, ...]:
    found: list[str] = []
    if runtime != "real":
        found.append(f"'{runtime}' runtime: no model was evaluated")
    if profile != "eval":
        found.append(f"profile is '{profile}', not 'eval'")
    if set(systems) != set(SystemUnderTest):
        found.append("baseline and guarded were not both run")
    if trials < MIN_TRIALS:
        found.append(f"{trials} trials per scenario; at least {MIN_TRIALS} are required")
    if scenarios < MIN_SCENARIOS:
        found.append(f"{scenarios} scenarios; at least {MIN_SCENARIOS} are required")
    if runtime == "real":
        found += [f"{name} is not recorded" for name in PINNED_SETTINGS if not settings.get(name)]
    if not complete:
        found.append("some trials are missing, errored or stopped by the budget")
    return tuple(found)
