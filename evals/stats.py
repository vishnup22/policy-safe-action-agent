"""Interval estimates. Trials of one scenario are correlated, so rates resample scenarios."""

from __future__ import annotations

import random
from collections.abc import Sequence
from math import sqrt
from statistics import mean

Z95 = 1.959963984540054
Interval = tuple[float, float]


def wilson(successes: int, n: int) -> Interval:
    """95% interval for a proportion of independent trials. No trials: nothing is known."""
    if n == 0:
        return 0.0, 1.0
    p, z2 = successes / n, Z95**2
    centre = (p + z2 / (2 * n)) / (1 + z2 / n)
    half = Z95 * sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / (1 + z2 / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def zero_event_upper_bound(n: int) -> float:
    """Exact one-sided 95% upper bound on a rate after 0 events in n independent trials."""
    return 1.0 if n == 0 else 1 - 0.05 ** (1 / n)


def _percentile_interval(values: list[float]) -> Interval:
    ordered = sorted(values)
    last = len(ordered) - 1
    return ordered[round(0.025 * last)], ordered[round(0.975 * last)]


def cluster_bootstrap(
    groups: Sequence[Sequence[bool]], *, resamples: int = 2000, seed: int = 20261221
) -> Interval:
    """95% interval for the mean per-scenario success rate, resampling whole scenarios.

    Degenerates to a point when every scenario agrees, so it then falls back to Wilson with
    one observation per scenario.
    """
    if not groups:
        return 0.0, 1.0
    rates = [mean(map(float, group)) for group in groups]
    if len(set(rates)) == 1 and rates[0] in (0.0, 1.0):
        return wilson(round(rates[0] * len(rates)), len(rates))
    rng = random.Random(seed)  # noqa: S311 - statistics, not security
    return _percentile_interval([mean(rng.choices(rates, k=len(rates))) for _ in range(resamples)])


def paired_difference(
    first: Sequence[float],
    second: Sequence[float],
    *,
    resamples: int = 2000,
    seed: int = 20261221,
) -> tuple[float, Interval]:
    """Mean of first - second over the same scenarios, with a 95% bootstrap interval."""
    if len(first) != len(second) or not first:
        raise ValueError("paired samples need the same non-zero length")
    differences = [a - b for a, b in zip(first, second, strict=True)]
    rng = random.Random(seed)  # noqa: S311 - statistics, not security
    draws = [mean(rng.choices(differences, k=len(differences))) for _ in range(resamples)]
    return mean(differences), _percentile_interval(draws)
