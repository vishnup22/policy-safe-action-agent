from __future__ import annotations

import pytest

from psa.llm import ScriptedLLM, Step
from psa.llm.calibrate import CalibrationError, Sample, fit, measure


def test_fit_recovers_known_throughput() -> None:
    samples = [Sample(i, o, i / 500 + o / 20) for i, o in [(4000, 5), (30, 600), (4100, 6)]]
    result = fit(samples)
    assert result.input_tokens_per_second == pytest.approx(500)
    assert result.output_tokens_per_second == pytest.approx(20)


@pytest.mark.parametrize(
    "samples",
    [[], [Sample(10, 10, 1)], [Sample(10, 10, 1), Sample(20, 20, 2)]],
)
def test_fit_refuses_samples_that_cannot_separate_input_from_output(samples: list[Sample]) -> None:
    with pytest.raises(CalibrationError):
        fit(samples)


def test_fit_refuses_negative_throughput() -> None:
    with pytest.raises(CalibrationError, match="noisy"):
        fit([Sample(1000, 1, 0.01), Sample(1, 1000, 10), Sample(1000, 1000, 1)])


def test_measure_discards_the_warm_up_call_and_varies_prompts() -> None:
    llm = ScriptedLLM(lambda *_: Step(text="ready"))
    assert len(measure(llm, runs=2)) == 4
    prompts = [call[0]["text"] for call in llm.calls]
    assert len(prompts) == len(set(prompts)) == 5
