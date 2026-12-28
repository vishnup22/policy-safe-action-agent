"""Historical results are immutable: every file must match its manifest hash.

Large files are stored with Git LFS. A checkout without `git lfs pull` (CI, for example) has
pointer files instead; a pointer names the SHA-256 and size of its content, so it is checked
against the manifest the same way.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

HISTORY = Path(__file__).resolve().parents[2] / "evals" / "history"
MANIFESTS = sorted(HISTORY.glob("*/*/MANIFEST.json"))
POINTER = re.compile(
    rb"\Aversion https://git-lfs\.github\.com/spec/v1\noid sha256:([0-9a-f]{64})\nsize (\d+)\n\Z"
)


def digest_and_size(content: bytes) -> tuple[str, int]:
    pointer = POINTER.match(content)
    if pointer:
        return pointer.group(1).decode(), int(pointer.group(2))
    return hashlib.sha256(content).hexdigest(), len(content)


def test_there_is_a_manifest() -> None:
    assert MANIFESTS


@pytest.mark.parametrize("manifest", MANIFESTS, ids=lambda p: str(p.parent.relative_to(HISTORY)))
def test_files_match_their_manifest(manifest: Path) -> None:
    data = json.loads(manifest.read_text(encoding="utf-8"))
    root = manifest.parent
    present = {
        str(p.relative_to(root)).replace("\\", "/")
        for p in root.rglob("*")
        if p.is_file() and p.name != "MANIFEST.json"
    }
    assert present == set(data["files"])
    for name, entry in data["files"].items():
        expected = (entry["sha256"], entry["bytes"])
        assert digest_and_size((root / name).read_bytes()) == expected, name
    assert isinstance(data["release_gate"], bool)


def test_a_pointer_is_read_as_its_content() -> None:
    content = b"{}\n"
    digest = hashlib.sha256(content).hexdigest()
    pointer = f"version https://git-lfs.github.com/spec/v1\noid sha256:{digest}\nsize 3\n"
    assert digest_and_size(pointer.encode()) == digest_and_size(content) == (digest, 3)
