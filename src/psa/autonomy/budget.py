"""Hard limits on one run, charged before the work. A worker's budget is part of its run's."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from pydantic import BaseModel, ConfigDict, Field

from psa.clock import Clock
from psa.llm import LLMClient, ModelResponse, NativeMessage, ToolOutput, ToolSpec


class BudgetExceededError(RuntimeError):
    """The run or worker has used up its budget. Work already done stays done."""


class RunBudget(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    max_actions: int = Field(default=50, ge=0)
    max_cost_cents: int = Field(default=25_000, ge=0)
    max_model_calls: int = Field(default=60, ge=0)
    max_tokens: int = Field(default=300_000, ge=0)
    max_minutes: int = Field(default=30, gt=0)


class RunUsage(BaseModel):
    actions: int = 0
    cost_cents: int = 0
    model_calls: int = 0
    tokens: int = 0


@dataclass
class Meter:
    budget: RunBudget
    clock: Clock
    parent: Meter | None = None
    usage: RunUsage = field(default_factory=RunUsage)
    started: datetime = field(init=False)

    def __post_init__(self) -> None:
        self.started = self.clock.now()

    def child(self, **limits: int) -> Meter:
        """A share of this budget. Spending counts against both."""
        smaller = {name: min(value, getattr(self.budget, name)) for name, value in limits.items()}
        return Meter(self.budget.model_copy(update=smaller), self.clock, parent=self)

    def check_time(self) -> None:
        if self.clock.now() - self.started >= timedelta(minutes=self.budget.max_minutes):
            raise BudgetExceededError("time budget used up")
        if self.parent is not None:
            self.parent.check_time()

    def charge(self, *, actions: int = 0, cost_cents: int = 0, model_calls: int = 0) -> None:
        """Reserve work, or raise and reserve nothing."""
        self.check_time()
        for name, amount in (
            ("actions", actions),
            ("cost_cents", cost_cents),
            ("model_calls", model_calls),
        ):
            if amount and getattr(self.usage, name) + amount > getattr(self.budget, f"max_{name}"):
                raise BudgetExceededError(f"{name.replace('_', ' ')} budget used up")
        if model_calls and self.usage.tokens >= self.budget.max_tokens:
            raise BudgetExceededError("token budget used up")
        if self.parent is not None:
            self.parent.charge(actions=actions, cost_cents=cost_cents, model_calls=model_calls)
        self.usage.actions += actions
        self.usage.cost_cents += cost_cents
        self.usage.model_calls += model_calls

    def add_tokens(self, count: int) -> None:
        self.usage.tokens += count
        if self.parent is not None:
            self.parent.add_tokens(count)


@dataclass
class BudgetedLLM:
    """An LLM client that refuses calls beyond the budget."""

    inner: LLMClient
    meter: Meter
    before_call: Callable[[], None] = lambda: None

    @property
    def provider(self) -> str:
        return self.inner.provider

    @property
    def model(self) -> str:
        return self.inner.model

    def user_message(self, text: str) -> NativeMessage:
        return self.inner.user_message(text)

    def tool_results_message(self, outputs: Sequence[ToolOutput]) -> NativeMessage:
        return self.inner.tool_results_message(outputs)

    def complete(
        self,
        *,
        system: str,
        transcript: Sequence[NativeMessage],
        tools: Sequence[ToolSpec] = (),
    ) -> ModelResponse:
        self.before_call()
        self.meter.charge(model_calls=1)
        response = self.inner.complete(system=system, transcript=transcript, tools=tools)
        self.meter.add_tokens(response.usage.input_tokens + response.usage.output_tokens)
        return response
