"""Model registry: licences (the D-02 gate), GPU reference prices and throughput calibrations.

The registry is data in `config/models.yaml` (override the path with PSA_MODELS_CONFIG).
Model IDs never live in code.
"""

from __future__ import annotations

import os
from datetime import date
from functools import cache
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

OPEN_LICENCES = frozenset({"apache-2.0", "mit"})
DEFAULT_PATH = Path(__file__).resolve().parents[3] / "config" / "models.yaml"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ModelEntry(_Frozen):
    id: str = Field(min_length=1, description="Hugging Face repo ID")
    licence: str = Field(min_length=1, description="Hub licence tag")
    revision: str | None = Field(default=None, description="Pinned Hub revision hash")
    aliases: tuple[str, ...] = ()
    owner_approval: date | None = Field(
        default=None, description="Date the owner approved a non-Apache/MIT licence (D-02)"
    )

    @property
    def approved(self) -> bool:
        return self.licence.lower() in OPEN_LICENCES or self.owner_approval is not None

    def names(self) -> set[str]:
        return {self.id.lower(), *(alias.lower() for alias in self.aliases)}


class GpuPrice(_Frozen):
    reference_hourly_usd: float = Field(gt=0)
    source: str
    provisional: bool = True


class Calibration(_Frozen):
    model: str = Field(min_length=1, description="Served model name, as in MODEL_CALL events")
    gpu: str
    quantization: str
    input_tokens_per_second: float = Field(gt=0)
    output_tokens_per_second: float = Field(gt=0)
    measured_at: date
    method: str = "single-stream"


class Registry(_Frozen):
    models: tuple[ModelEntry, ...] = ()
    gpus: dict[str, GpuPrice] = Field(default_factory=dict)
    calibrations: tuple[Calibration, ...] = ()

    @model_validator(mode="after")
    def _consistent(self) -> Registry:
        seen: set[str] = set()
        for entry in self.models:
            names = entry.names()
            if seen & names:
                raise ValueError(f"model name listed twice: {sorted(seen & names)}")
            seen |= names
        keys = [(c.model.lower(), c.gpu) for c in self.calibrations]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate calibration for a (model, gpu) pair")
        unknown = {c.gpu for c in self.calibrations} - self.gpus.keys()
        if unknown:
            raise ValueError(f"calibration for a GPU without a reference price: {sorted(unknown)}")
        return self

    def find(self, model: str) -> ModelEntry | None:
        name = model.strip().lower()
        return next((m for m in self.models if name in m.names()), None)

    def calibration(self, model: str, gpu: str) -> Calibration | None:
        name = model.strip().lower()
        return next(
            (c for c in self.calibrations if c.model.lower() == name and c.gpu == gpu), None
        )


def load_registry(path: Path) -> Registry:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return Registry.model_validate(raw)


@cache
def _cached(path: str) -> Registry:
    return load_registry(Path(path))


def registry() -> Registry:
    return _cached(os.environ.get("PSA_MODELS_CONFIG", "").strip() or str(DEFAULT_PATH))
