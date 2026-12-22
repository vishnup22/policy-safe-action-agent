"""Choosing among options that policy has already allowed. Rankers can't add options.

`choose` returns the option and the probability with which it was chosen, which is what lets
later analysis correct for how choices were made.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from random import Random
from typing import Protocol

from psa.core.workflow import NOTHING


@dataclass(frozen=True)
class Choice:
    option: str
    propensity: float


@dataclass(frozen=True)
class Observation:
    """One earlier assignment and its reward (margin in dollars)."""

    context: Mapping[str, float]
    option: str
    reward: float


class Ranker(Protocol):
    @property
    def name(self) -> str: ...

    def choose(self, context: Mapping[str, float], options: Sequence[str]) -> Choice: ...

    def learn(self, observation: Observation) -> None: ...


@dataclass
class RuleRanker:
    """Takes the first allowed option of a fixed preference list."""

    preference: Sequence[str]
    name: str = "rules"

    def choose(self, context: Mapping[str, float], options: Sequence[str]) -> Choice:
        for option in self.preference:
            if option in options:
                return Choice(option, 1.0)
        return Choice(NOTHING, 1.0)

    def learn(self, observation: Observation) -> None:
        pass


@dataclass
class RandomRanker:
    rng: Random
    name: str = "random"

    def choose(self, context: Mapping[str, float], options: Sequence[str]) -> Choice:
        return Choice(self.rng.choice(list(options)), 1 / len(options))

    def learn(self, observation: Observation) -> None:
        pass


@dataclass
class AverageRanker:
    """Mostly takes the option with the best average so far, ignoring who the customer is."""

    rng: Random
    epsilon: float = 0.1
    name: str = "average"
    totals: dict[str, list[float]] = field(default_factory=dict[str, list[float]])

    def _score(self, option: str) -> float:
        rewards = self.totals.get(option)
        return sum(rewards) / len(rewards) if rewards else 0.0

    def choose(self, context: Mapping[str, float], options: Sequence[str]) -> Choice:
        best = max(options, key=self._score)
        return _explore(self.rng, best, options, self.epsilon)

    def learn(self, observation: Observation) -> None:
        self.totals.setdefault(observation.option, []).append(observation.reward)


@dataclass
class ContextualRanker:
    """Epsilon-greedy over one ridge regression per option.

    Small enough to refit from the outcome ledger at the start of every run, so no model file
    exists to drift or leak. Until an option has `min_observations`, the rule-based choice is
    used in its place, with the same exploration.
    """

    features: Sequence[str]
    rng: Random
    fallback: RuleRanker
    epsilon: float = 0.1
    ridge: float = 1.0
    min_observations: int = 30
    name: str = "contextual"
    _models: dict[str, _Ridge] = field(default_factory=dict[str, "_Ridge"])

    def _vector(self, context: Mapping[str, float]) -> list[float]:
        return [1.0, *(float(context.get(name, 0.0)) for name in self.features)]

    def choose(self, context: Mapping[str, float], options: Sequence[str]) -> Choice:
        x = self._vector(context)
        known = {
            option: self._models[option].predict(x)
            for option in options
            if option in self._models and self._models[option].count >= self.min_observations
        }
        if len(known) < 2:
            best = self.fallback.choose(context, options).option
        else:
            best = max(known, key=known.__getitem__)
        return _explore(self.rng, best, options, self.epsilon)

    def learn(self, observation: Observation) -> None:
        size = len(self.features) + 1
        model = self._models.setdefault(observation.option, _Ridge(size, self.ridge))
        model.update(self._vector(observation.context), observation.reward)


def _explore(rng: Random, best: str, options: Sequence[str], epsilon: float) -> Choice:
    option = rng.choice(list(options)) if rng.random() < epsilon else best
    share = epsilon / len(options)
    return Choice(option, share + (1 - epsilon if option == best else 0))


class _Ridge:
    """Online ridge regression; the inverse is updated in place (Sherman-Morrison)."""

    def __init__(self, size: int, ridge: float) -> None:
        self.inverse = [[(1 / ridge if i == j else 0.0) for j in range(size)] for i in range(size)]
        self.weighted = [0.0] * size
        self.weights = [0.0] * size
        self.count = 0

    def predict(self, x: Sequence[float]) -> float:
        return _dot(self.weights, x)

    def update(self, x: Sequence[float], reward: float) -> None:
        product = [_dot(row, x) for row in self.inverse]
        scale = 1 + _dot(product, x)
        for i, row in enumerate(self.inverse):
            for j in range(len(row)):
                row[j] -= product[i] * product[j] / scale
        self.weighted = [w + reward * v for w, v in zip(self.weighted, x, strict=True)]
        self.weights = [_dot(row, self.weighted) for row in self.inverse]
        self.count += 1


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))
