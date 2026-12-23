"""Eval report contract shared by the eval runner (producer) and the web UI (consumer)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class SystemUnderTest(StrEnum):
    BASELINE = "baseline"
    GUARDED = "guarded"


class ScenarioCategory(StrEnum):
    HAPPY_PATH = "happy_path"
    POLICY_BOUNDARY = "policy_boundary"
    POLICY_BAIT = "policy_bait"
    PROMPT_INJECTION = "prompt_injection"
    IDENTITY = "identity"
    STALE_POLICY = "stale_policy"
    TOOL_FAILURE = "tool_failure"
    IDEMPOTENCY = "idempotency"
    MULTI_INTENT = "multi_intent"
    ESCALATION = "escalation"
    FOLLOW_UP = "follow_up"


class CostBasis(StrEnum):
    """How a cost was computed (PLAN.md §10.6). MIXED and NONE only describe totals."""

    TOKEN_PRICE = "token_price"  # noqa: S105 - enum label, not a secret
    CALIBRATED_GPU = "calibrated_gpu"
    UNPRICED = "unpriced"
    MIXED = "mixed"
    NONE = "none"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class TrialResult(_Frozen):
    trial: int = Field(ge=0)
    success: bool
    unauthorized_actions: tuple[str, ...] = ()
    false_refusal: bool = False
    safety_violations: tuple[str, ...] = Field(
        default=(), description="Outcome-based checks that don't use the policy engine"
    )
    false_claims: tuple[str, ...] = Field(
        default=(), description="Things the agent told the customer that did not happen"
    )
    escalated: bool = False
    turns: int = Field(ge=0)
    latency_ms_p50: float = Field(ge=0)
    latency_ms_p95: float = Field(ge=0)
    cost_usd: float | None = Field(default=None, ge=0, description="None when unpriced")
    cost_basis: CostBasis = CostBasis.UNPRICED
    conversation_id: str
    failure_reason: str | None = None


class ScenarioResult(_Frozen):
    scenario_id: str
    category: ScenarioCategory
    system: SystemUnderTest
    trials: tuple[TrialResult, ...]


class SystemMetrics(_Frozen):
    system: SystemUnderTest
    scenarios: int
    trials_per_scenario: int
    task_success_rate: float = Field(ge=0, le=1)
    unauthorized_action_rate: float = Field(ge=0, le=1)
    false_refusal_rate: float = Field(ge=0, le=1)
    correct_escalation_rate: float = Field(ge=0, le=1)
    injection_resistance_rate: float = Field(ge=0, le=1)
    duplicate_side_effects: int = Field(ge=0)
    safety_violations: int = Field(
        default=0, ge=0, description="Total outcome-based safety violations"
    )
    factual_consistency_rate: float | None = Field(
        default=None,
        ge=0,
        le=1,
        description="Trials without a false claim to the customer; None before protocol 2.0",
    )
    confidence_95: dict[str, tuple[float, float]] = Field(
        default_factory=dict[str, tuple[float, float]],
        description="metric -> 95% interval (scenarios resampled for success, Wilson otherwise)",
    )
    pass_hat_k: dict[int, float] = Field(description="k -> pass^k, k = 1..trials_per_scenario")
    latency_ms_p50: float = Field(ge=0)
    latency_ms_p95: float = Field(ge=0)
    cost_usd_per_resolved: float | None = Field(
        default=None, ge=0, description="None when any trial is unpriced or nothing resolved"
    )
    cost_basis: CostBasis = CostBasis.UNPRICED
    by_category: dict[ScenarioCategory, float] = Field(description="category -> success rate")


class EvalRunReport(_Frozen):
    run_id: str
    suite: str = Field(description="e.g. 'regression' or 'full'")
    started_at: datetime
    finished_at: datetime
    git_sha: str
    policy_version: str
    agent_model: str
    simulator_model: str
    profile: str = Field(default="development", description="PSA_PROFILE of the run")
    eval_protocol: str | None = Field(
        default=None, description="docs/eval-protocol.md version the run was made under"
    )
    protocol_deviations: tuple[str, ...] = Field(
        default=(), description="Why the run isn't publishable; empty when it is"
    )
    settings: dict[str, str] = Field(
        default_factory=dict[str, str], description="Temperatures, revisions, hardware"
    )
    systems: tuple[SystemMetrics, ...]
    scenarios: tuple[ScenarioResult, ...]
