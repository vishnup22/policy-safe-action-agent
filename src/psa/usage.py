"""Model usage totals (calls, tokens, latency, cost) summed from MODEL_CALL events."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from psa.domain import Event, EventType
from psa.llm.pricing import event_cost, total_cost
from psa.llm.types import CostBasis


@dataclass(frozen=True)
class ModelUsage:
    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0
    cost_usd: float | None = 0.0
    cost_basis: CostBasis = CostBasis.NONE


def model_usage(events: Iterable[Event]) -> ModelUsage:
    calls = [e.payload for e in events if e.type is EventType.MODEL_CALL]
    cost = total_cost(event_cost(c) for c in calls)
    return ModelUsage(
        model_calls=len(calls),
        input_tokens=sum(int(c.get("input_tokens", 0)) for c in calls),
        output_tokens=sum(int(c.get("output_tokens", 0)) for c in calls),
        latency_ms=round(sum(float(c.get("latency_ms", 0)) for c in calls), 2),
        cost_usd=None if cost.usd is None else round(cost.usd, 6),
        cost_basis=cost.basis,
    )


def turn_metrics(events: Iterable[Event]) -> dict[str, int | float | str]:
    usage = model_usage(events)
    metrics: dict[str, int | float | str] = {
        "psa.model_calls": usage.model_calls,
        "gen_ai.usage.input_tokens": usage.input_tokens,
        "gen_ai.usage.output_tokens": usage.output_tokens,
        "psa.model_latency_ms": usage.latency_ms,
        "psa.cost_basis": usage.cost_basis.value,
    }
    if usage.cost_usd is not None:
        metrics["psa.cost_usd"] = usage.cost_usd
    return metrics
