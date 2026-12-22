"""Cost of a model call and the basis it was computed on (PLAN.md §10.6).

- `token_price`: per-token list prices. Defaults are Anthropic first-party list prices as of
  2026-11-03; override or add a model with LLM_PRICE_<MODEL>="<input>,<output>" in USD per
  million tokens, where <MODEL> is the model name upper-cased with every other character
  replaced by "_", e.g. LLM_PRICE_CLAUDE_OPUS_5_5="4,20" or LLM_PRICE_QWEN2_5_14B="0,0".
- `calibrated_gpu`: self-hosted models, priced from measured throughput on a reference GPU
  (`calibrations` and `gpus` in config/models.yaml). PSA_GPU names the GPU serving the model.
- `unpriced`: anything else. Cost is None, never 0, so an unpriced model never looks free.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable
from dataclasses import dataclass

from psa.llm.registry import Registry, registry
from psa.llm.types import CostBasis, Usage

DEFAULT_PRICES: dict[str, tuple[float, float]] = {
    "claude-fable-5-2": (8.0, 40.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-opus-5": (5.0, 25.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-sonnet-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}
CACHE_READ_FACTOR = 0.1
CACHE_WRITE_FACTOR = 1.25
SELF_HOSTED_PROVIDERS = frozenset({"ollama", "ollama_openai", "lmstudio", "openai_compat", "vllm"})


@dataclass(frozen=True)
class Cost:
    usd: float | None
    basis: CostBasis


def price_for(model: str) -> tuple[float, float] | None:
    override = os.environ.get("LLM_PRICE_" + re.sub(r"[^A-Z0-9]", "_", model.upper()))
    if override:
        input_price, output_price = (float(x) for x in override.split(","))
        return input_price, output_price
    return DEFAULT_PRICES.get(model)


def _token_cost(prices: tuple[float, float], usage: Usage) -> float:
    input_price, output_price = prices
    per = 1_000_000
    return (
        usage.input_tokens * input_price / per
        + usage.cache_read_input_tokens * input_price * CACHE_READ_FACTOR / per
        + usage.cache_creation_input_tokens * input_price * CACHE_WRITE_FACTOR / per
        + usage.output_tokens * output_price / per
    )


def call_cost(provider: str, model: str, usage: Usage, *, models: Registry | None = None) -> Cost:
    prices = price_for(model)
    if prices is not None:
        return Cost(_token_cost(prices, usage), CostBasis.TOKEN_PRICE)
    gpu = os.environ.get("PSA_GPU", "").strip()
    if provider in SELF_HOSTED_PROVIDERS and gpu:
        table = models or registry()
        calibration = table.calibration(model, gpu)
        if calibration is not None:
            seconds = (
                usage.input_tokens + usage.cache_read_input_tokens
            ) / calibration.input_tokens_per_second + (
                usage.output_tokens / calibration.output_tokens_per_second
            )
            hourly = table.gpus[gpu].reference_hourly_usd
            return Cost(seconds * hourly / 3600, CostBasis.CALIBRATED_GPU)
    return Cost(None, CostBasis.UNPRICED)


def total_cost(costs: Iterable[Cost]) -> Cost:
    """Sum costs. Any unpriced part makes the total unpriced; no priced parts is `none`."""
    items = [c for c in costs if c.basis is not CostBasis.NONE]
    if not items:
        return Cost(0.0, CostBasis.NONE)
    if any(c.usd is None or c.basis is CostBasis.UNPRICED for c in items):
        return Cost(None, CostBasis.UNPRICED)
    bases = {c.basis for c in items}
    basis = bases.pop() if len(bases) == 1 else CostBasis.MIXED
    return Cost(sum(c.usd or 0.0 for c in items), basis)


def event_cost(payload: dict[str, object]) -> Cost:
    """Cost recorded on a MODEL_CALL event. Events written before cost bases existed carry
    only `cost_usd`; a 0 there meant "unpriced", so it is read back as unpriced."""
    raw_basis = payload.get("cost_basis")
    raw_usd = payload.get("cost_usd")
    usd = float(raw_usd) if isinstance(raw_usd, int | float) else None
    if raw_basis is None:
        if usd:
            return Cost(usd, CostBasis.TOKEN_PRICE)
        return Cost(None, CostBasis.UNPRICED)
    return Cost(usd, CostBasis(str(raw_basis)))
