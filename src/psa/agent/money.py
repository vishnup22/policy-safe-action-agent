"""Show amounts to the model the way it has to say them."""

from __future__ import annotations

from typing import Any


def with_dollars(node: Any) -> Any:
    """Add `amount: "$1.00"` beside every `amount_cents: 100`, so 100 can't pass for $100."""
    if isinstance(node, list):
        return [with_dollars(item) for item in node]
    if not isinstance(node, dict):
        return node
    result: dict[str, Any] = {}
    for key, value in node.items():
        result[key] = with_dollars(value)
        if key.endswith("_cents") and isinstance(value, int):
            sign = "-" if value < 0 else ""
            result.setdefault(
                key.removesuffix("_cents"), f"{sign}${abs(value) // 100:,}.{abs(value) % 100:02d}"
            )
    return result
