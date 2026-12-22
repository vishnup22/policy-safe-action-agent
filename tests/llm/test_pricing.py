import pytest

from psa.domain import CostBasis
from psa.llm.pricing import Cost, call_cost, event_cost, total_cost
from psa.llm.registry import Registry
from psa.llm.types import Usage

CALIBRATED = Registry.model_validate(
    {
        "gpus": {"t4": {"reference_hourly_usd": 0.36, "source": "test"}},
        "calibrations": [
            {
                "model": "open:7b",
                "gpu": "t4",
                "quantization": "q4_K_M",
                "input_tokens_per_second": 1000,
                "output_tokens_per_second": 20,
                "measured_at": "2026-12-16",
            }
        ],
    }
)
USAGE = Usage(input_tokens=3000, output_tokens=40)


def test_calibrated_gpu_cost(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PSA_GPU", "t4")
    cost = call_cost("ollama", "Open:7B", USAGE, models=CALIBRATED)
    # 3000 / 1000 s prefill + 40 / 20 s decode = 5 GPU-seconds at $0.36/h
    assert cost.basis is CostBasis.CALIBRATED_GPU
    assert cost.usd == pytest.approx(5 * 0.36 / 3600)


def test_calibration_needs_gpu_and_self_hosting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PSA_GPU", raising=False)
    assert call_cost("ollama", "open:7b", USAGE, models=CALIBRATED) == Cost(
        None, CostBasis.UNPRICED
    )
    monkeypatch.setenv("PSA_GPU", "a100")
    assert call_cost("ollama", "open:7b", USAGE, models=CALIBRATED).usd is None
    monkeypatch.setenv("PSA_GPU", "t4")
    # A hosted router serving the same name is not our GPU.
    assert call_cost("openrouter", "open:7b", USAGE, models=CALIBRATED).usd is None


def test_token_price_wins_over_calibration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PSA_GPU", "t4")
    monkeypatch.setenv("LLM_PRICE_OPEN_7B", "1,2")
    cost = call_cost("ollama", "open:7b", USAGE, models=CALIBRATED)
    assert cost.basis is CostBasis.TOKEN_PRICE
    assert cost.usd == pytest.approx((3000 * 1 + 40 * 2) / 1_000_000)


def test_total_cost_rules() -> None:
    priced = Cost(0.5, CostBasis.TOKEN_PRICE)
    gpu = Cost(0.25, CostBasis.CALIBRATED_GPU)
    unpriced = Cost(None, CostBasis.UNPRICED)
    nothing = Cost(0.0, CostBasis.NONE)
    assert total_cost([]) == Cost(0.0, CostBasis.NONE)
    assert total_cost([nothing, nothing]) == Cost(0.0, CostBasis.NONE)
    assert total_cost([priced, nothing, priced]) == Cost(1.0, CostBasis.TOKEN_PRICE)
    assert total_cost([priced, gpu]) == Cost(0.75, CostBasis.MIXED)
    assert total_cost([priced, unpriced]) == Cost(None, CostBasis.UNPRICED)


def test_event_cost_reads_new_and_legacy_payloads() -> None:
    assert event_cost({"cost_usd": 0.01, "cost_basis": "calibrated_gpu"}) == Cost(
        0.01, CostBasis.CALIBRATED_GPU
    )
    assert event_cost({"cost_usd": None, "cost_basis": "unpriced"}) == Cost(
        None, CostBasis.UNPRICED
    )
    assert event_cost({"cost_usd": 0.02}) == Cost(0.02, CostBasis.TOKEN_PRICE)
    assert event_cost({"cost_usd": 0.0}) == Cost(None, CostBasis.UNPRICED)
