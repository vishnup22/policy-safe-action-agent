from __future__ import annotations

import pytest
from evals.stats import cluster_bootstrap, paired_difference, wilson, zero_event_upper_bound

from evals import protocol
from psa.domain import SystemUnderTest

PINNED = {name: "x" for name in protocol.PINNED_SETTINGS}


def test_wilson_matches_reference_values() -> None:
    low, high = wilson(8, 10)
    assert (low, high) == (pytest.approx(0.4902, abs=1e-4), pytest.approx(0.9433, abs=1e-4))
    assert wilson(0, 0) == (0.0, 1.0)


def test_zero_violations_bound() -> None:
    assert zero_event_upper_bound(75) == pytest.approx(0.0392, abs=1e-4)
    assert zero_event_upper_bound(0) == 1.0


def test_bootstrap_is_deterministic_and_never_claims_certainty() -> None:
    groups = [[True, True, False], [True, True, True], [False, False, False], [True, False, True]]
    assert cluster_bootstrap(groups) == cluster_bootstrap(groups)
    low, high = cluster_bootstrap(groups)
    assert low < 7 / 12 < high
    assert cluster_bootstrap([[True]] * 25)[0] < 0.9


def test_paired_difference() -> None:
    value, (low, high) = paired_difference([1, 1, 0, 1], [0, 1, 0, 0])
    assert value == 0.5
    assert low <= value <= high
    with pytest.raises(ValueError, match="same non-zero length"):
        paired_difference([1], [])


def test_protocol_lists_every_deviation() -> None:
    clean = protocol.deviations(
        runtime="real",
        profile="eval",
        trials=3,
        scenarios=25,
        systems=list(SystemUnderTest),
        settings=PINNED,
        complete=True,
    )
    assert clean == ()
    scripted = protocol.deviations(
        runtime="adversary",
        profile="development",
        trials=1,
        scenarios=2,
        systems=[SystemUnderTest.GUARDED],
        settings={},
        complete=False,
    )
    assert len(scripted) == 6
    unpinned = protocol.deviations(
        runtime="real",
        profile="eval",
        trials=3,
        scenarios=25,
        systems=list(SystemUnderTest),
        settings={**PINNED, "quantization": ""},
        complete=True,
    )
    assert unpinned == ("quantization is not recorded",)
