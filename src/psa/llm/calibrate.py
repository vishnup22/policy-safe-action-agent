"""Measure a self-hosted model's single-stream throughput for cost accounting.

    PSA_GPU=t4 uv run python -m psa.llm.calibrate --quantization q4_K_M [--runs 3]

Calls the model configured by LLM_PROVIDER / LLM_MODEL, fits seconds = input/a + output/b by
least squares, and prints a `calibrations` entry to review and paste into config/models.yaml.
It never edits the registry. Hosted providers are refused: their calls have token prices.
"""

from __future__ import annotations

import argparse
import os
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

import yaml

from psa.llm import LLMClient, client_from_env
from psa.llm.pricing import SELF_HOSTED_PROVIDERS

SHORT = "Reply with the single word: ready."
LONG_INPUT = "Reply with the single word: ready. Ignore this filler text. " + (
    "larkspur goods catalogue entry " * 600
)
LONG_OUTPUT = "Count from 1 to 200, one number per line, with no other text."


class CalibrationError(RuntimeError):
    pass


@dataclass(frozen=True)
class Sample:
    input_tokens: int
    output_tokens: int
    seconds: float


@dataclass(frozen=True)
class Throughput:
    input_tokens_per_second: float
    output_tokens_per_second: float


def fit(samples: Sequence[Sample]) -> Throughput:
    """Least-squares fit of seconds = x * input_tokens + y * output_tokens."""
    ii = sum(s.input_tokens**2 for s in samples)
    oo = sum(s.output_tokens**2 for s in samples)
    io = sum(s.input_tokens * s.output_tokens for s in samples)
    it = sum(s.input_tokens * s.seconds for s in samples)
    ot = sum(s.output_tokens * s.seconds for s in samples)
    determinant = ii * oo - io * io
    if len(samples) < 2 or determinant <= 0:
        raise CalibrationError("samples do not separate input from output throughput")
    per_input = (it * oo - ot * io) / determinant
    per_output = (ot * ii - it * io) / determinant
    if per_input <= 0 or per_output <= 0:
        raise CalibrationError("measurements are too noisy to fit; rerun with more --runs")
    return Throughput(1 / per_input, 1 / per_output)


def measure(llm: LLMClient, runs: int) -> list[Sample]:
    def call(prompt: str) -> Sample:
        r = llm.complete(system="Follow the instruction.", transcript=[llm.user_message(prompt)])
        if not r.usage.input_tokens or not r.usage.output_tokens:
            raise CalibrationError("the server did not report token usage")
        return Sample(r.usage.input_tokens, r.usage.output_tokens, r.latency_ms / 1000)

    call(SHORT)  # loads the model; not counted
    # A unique prefix per call stops a prompt cache from making input look free.
    return [
        call(f"[run {run}.{kind}] {prompt}")
        for run in range(runs)
        for kind, prompt in enumerate((LONG_INPUT, LONG_OUTPUT))
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quantization", required=True)
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    gpu = os.environ.get("PSA_GPU", "").strip()
    if not gpu:
        parser.error("set PSA_GPU to a GPU listed in config/models.yaml")
    if args.runs < 1:
        parser.error("--runs must be positive")
    llm = client_from_env("LLM")
    if llm.provider not in SELF_HOSTED_PROVIDERS:
        parser.error(f"{llm.provider} is a hosted provider; calibration is for self-hosted models")
    result = fit(measure(llm, args.runs))
    entry = {
        "model": llm.model,
        "gpu": gpu,
        "quantization": args.quantization,
        "input_tokens_per_second": round(result.input_tokens_per_second, 1),
        "output_tokens_per_second": round(result.output_tokens_per_second, 1),
        "measured_at": datetime.now(UTC).date().isoformat(),
    }
    print(yaml.safe_dump([entry], sort_keys=False), end="")


if __name__ == "__main__":
    main()
