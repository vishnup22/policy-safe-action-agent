"""JSON-schema helpers for tool definitions (inline $refs so every provider accepts them)."""

from __future__ import annotations

from typing import Any

from psa.core.registry import ActionSpec


def _inline(node: Any, defs: dict[str, Any]) -> Any:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/$defs/"):
            return _inline(defs[ref.removeprefix("#/$defs/")], defs)
        return {k: _inline(v, defs) for k, v in node.items() if k not in {"$defs", "title"}}
    if isinstance(node, list):
        return [_inline(v, defs) for v in node]
    return node


def args_schema(spec: ActionSpec) -> dict[str, Any]:
    """Input schema for an action's arguments, without the `action` discriminator."""
    raw = spec.args_model.model_json_schema()
    schema: dict[str, Any] = _inline(raw, raw.get("$defs", {}))
    schema["properties"].pop("action", None)
    schema["required"] = [r for r in schema.get("required", []) if r != "action"]
    if spec.session_customer is not None:
        schema["required"] = [r for r in schema["required"] if r != spec.session_customer]
        schema["properties"][spec.session_customer]["description"] = (
            "Leave out: the signed-in customer is used. Never guess an id."
        )
    for name, prop in schema["properties"].items():
        if name.endswith("_cents"):
            prop.setdefault("description", "Integer cents: $100.00 is 10000.")
    schema.pop("description", None)  # internal docstrings aren't for the model
    return schema
