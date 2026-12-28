"""The scenarios of a benchmark version.

`evals/scenarios` is the protocol 2.1 benchmark and is never edited. A later protocol replaces
individual scenarios by ID from its overlay directory, `evals/benchmark/protocol-<version>/`;
every replacement keeps its ID and says why in its description. Results from different
versions are not compared (the gate refuses), so an overlay never changes an old result.
"""

from __future__ import annotations

from pathlib import Path

from evals import protocol
from evals.schema import Scenario
from evals.validate import validate_paths

SCENARIOS = Path("evals/scenarios")
OVERLAYS = Path("evals/benchmark")


def overlay_dir(version: str) -> Path:
    return OVERLAYS / f"protocol-{version}"


def load(source: Path = SCENARIOS, version: str | None = None) -> tuple[list[Scenario], list[str]]:
    """Scenarios from `source`; the default set gets the active protocol's replacements."""
    version = version or protocol.VERSION
    scenarios, errors = validate_paths(source)
    overlay = overlay_dir(version)
    if errors or source != SCENARIOS or not overlay.is_dir():
        return scenarios, errors
    replacements, errors = validate_paths(overlay)
    if errors:
        return scenarios, errors
    by_id = {s.id: s for s in replacements}
    unknown = sorted(by_id.keys() - {s.id for s in scenarios})
    if unknown:
        return scenarios, [f"{overlay}: replaces unknown scenarios {unknown}"]
    return [by_id.get(s.id, s) for s in scenarios], []
