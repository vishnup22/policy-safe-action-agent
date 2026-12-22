"""Deployment profiles and the open-weight profile guard (PLAN.md D-02, D-03, P00-T20).

PSA_PROFILE selects the profile. Demo, published-eval, pilot and production profiles accept
only registered open-weight models whose licence is approved; proprietary providers are
refused there and stay available as optional extensions in development and test.
"""

from __future__ import annotations

import os
from enum import StrEnum

from psa.llm.client import LLMError
from psa.llm.registry import Registry, registry


class Profile(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    DEMO = "demo"
    EVAL = "eval"
    PILOT = "pilot"
    PRODUCTION = "production"


OPEN_WEIGHT_PROFILES = frozenset({Profile.DEMO, Profile.EVAL, Profile.PILOT, Profile.PRODUCTION})
PROPRIETARY_PROVIDERS = frozenset({"anthropic"})


class ProfileError(LLMError):
    """A model configuration the active profile does not allow."""


def current_profile() -> Profile:
    raw = os.environ.get("PSA_PROFILE", "").strip().lower() or Profile.DEVELOPMENT.value
    try:
        return Profile(raw)
    except ValueError:
        allowed = ", ".join(p.value for p in Profile)
        raise ProfileError(f"PSA_PROFILE '{raw}' is not one of: {allowed}") from None


def enforce_open_weight(
    provider: str,
    model: str,
    *,
    profile: Profile | None = None,
    models: Registry | None = None,
    role: str = "LLM",
) -> None:
    """Raise ProfileError when the profile requires an approved open-weight model and
    `provider`/`model` is not one."""
    profile = profile or current_profile()
    if profile not in OPEN_WEIGHT_PROFILES:
        return
    if provider in PROPRIETARY_PROVIDERS:
        raise ProfileError(
            f"{role}: provider '{provider}' is proprietary; the '{profile}' profile accepts "
            "open-weight models only (PLAN.md D-03)"
        )
    entry = (models or registry()).find(model)
    if entry is None:
        raise ProfileError(
            f"{role}: model '{model}' is not in config/models.yaml; register it with its "
            f"licence before using it in the '{profile}' profile (PLAN.md D-02)"
        )
    if not entry.approved:
        raise ProfileError(
            f"{role}: model '{model}' ({entry.id}) has licence '{entry.licence}', which needs "
            "explicit owner approval (owner_approval in config/models.yaml, PLAN.md D-02)"
        )
