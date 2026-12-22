from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from psa.llm import client_from_env
from psa.llm.profiles import Profile, ProfileError, current_profile, enforce_open_weight
from psa.llm.registry import DEFAULT_PATH, ModelEntry, Registry, load_registry, registry

REGISTRY = Registry(
    models=(
        ModelEntry(id="Org/Open-7B", licence="apache-2.0", aliases=("open:7b",)),
        ModelEntry(id="Org/Mit-4B", licence="MIT"),
        ModelEntry(id="Org/Custom-8B", licence="llama3.1", aliases=("custom:8b",)),
        ModelEntry(
            id="Org/Approved-3B",
            licence="other",
            aliases=("approved:3b",),
            owner_approval=date(2026, 12, 16),
        ),
    )
)


def test_shipped_registry_is_valid_and_has_the_default_model() -> None:
    shipped = load_registry(DEFAULT_PATH)
    default = shipped.find("qwen2.5:14b")
    assert default is not None
    assert default.approved
    llama = shipped.find("llama3.1:8b")
    assert llama is not None
    assert not llama.approved
    assert shipped.calibrations == ()


def test_lookup_is_exact_and_case_insensitive() -> None:
    assert REGISTRY.find("OPEN:7B") == REGISTRY.find("org/open-7b")
    assert REGISTRY.find("open:7b-q4") is None


def test_licence_gate() -> None:
    approved = {m.id: m.approved for m in REGISTRY.models}
    assert approved == {
        "Org/Open-7B": True,
        "Org/Mit-4B": True,
        "Org/Custom-8B": False,
        "Org/Approved-3B": True,
    }


def test_registry_rejects_duplicates_and_unpriced_calibrations() -> None:
    with pytest.raises(ValidationError, match="listed twice"):
        Registry(
            models=(
                ModelEntry(id="A/x", licence="mit", aliases=("x",)),
                ModelEntry(id="B/y", licence="mit", aliases=("X",)),
            )
        )
    with pytest.raises(ValidationError, match="reference price"):
        Registry.model_validate(
            {
                "calibrations": [
                    {
                        "model": "x",
                        "gpu": "t4",
                        "quantization": "q4",
                        "input_tokens_per_second": 1,
                        "output_tokens_per_second": 1,
                        "measured_at": "2026-12-16",
                    }
                ]
            }
        )


@pytest.mark.parametrize("profile", [Profile.DEVELOPMENT, Profile.TEST])
def test_development_profiles_allow_anything(profile: Profile) -> None:
    enforce_open_weight("anthropic", "claude-opus-5-5", profile=profile, models=REGISTRY)
    enforce_open_weight("ollama", "custom:8b", profile=profile, models=REGISTRY)


@pytest.mark.parametrize("profile", [Profile.DEMO, Profile.EVAL, Profile.PILOT, Profile.PRODUCTION])
def test_open_weight_profiles_refuse_proprietary_unknown_and_unapproved(profile: Profile) -> None:
    enforce_open_weight("ollama", "open:7b", profile=profile, models=REGISTRY)
    enforce_open_weight("huggingface", "Org/Mit-4B", profile=profile, models=REGISTRY)
    enforce_open_weight("ollama", "approved:3b", profile=profile, models=REGISTRY)
    with pytest.raises(ProfileError, match="proprietary"):
        enforce_open_weight("anthropic", "open:7b", profile=profile, models=REGISTRY)
    with pytest.raises(ProfileError, match=r"not in config/models\.yaml"):
        enforce_open_weight("openrouter", "vendor/closed-model", profile=profile, models=REGISTRY)
    with pytest.raises(ProfileError, match="owner approval"):
        enforce_open_weight("ollama", "custom:8b", profile=profile, models=REGISTRY)


def test_profile_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PSA_PROFILE", raising=False)
    assert current_profile() is Profile.DEVELOPMENT
    monkeypatch.setenv("PSA_PROFILE", "Eval")
    assert current_profile() is Profile.EVAL
    monkeypatch.setenv("PSA_PROFILE", "staging")
    with pytest.raises(ProfileError, match="not one of"):
        current_profile()


def test_client_from_env_applies_the_guard_to_each_role(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PSA_PROFILE", "eval")
    monkeypatch.setenv("SIM_LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("SIM_LLM_MODEL", "claude-haiku-5-5")
    with pytest.raises(ProfileError, match="SIM_LLM: provider 'anthropic'"):
        client_from_env("SIM_LLM")
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("LLM_MODEL", "llama3.1:8b")
    with pytest.raises(ProfileError, match=r"LLM: model 'llama3\.1:8b'"):
        client_from_env("LLM")
    monkeypatch.setenv("LLM_MODEL", "qwen2.5:14b")
    assert client_from_env("LLM").model == "qwen2.5:14b"


def test_registry_path_override(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    path = tmp_path / "models.yaml"
    path.write_text("models:\n  - id: Org/Only\n    licence: mit\n", encoding="utf-8")
    monkeypatch.setenv("PSA_MODELS_CONFIG", str(path))
    assert [m.id for m in registry().models] == ["Org/Only"]
