"""Turn what a model wrote into action arguments, the same way for both agents.

Models are poor at arithmetic and bookkeeping that code does exactly:

- **Follow-up times.** The model may give `delay` ("in 90 minutes") or a local time with an
  IANA `time_zone`; the time is computed here from the runtime's clock. `due_at` still reaches
  policy as a concrete UTC time, so the follow-up window is judged on the real value.
- **Order references.** A ticket or reminder that leaves out `order_id` while the customer named
  exactly one existing order is linked to that order. Nothing is decided here: for the guarded
  agent, policy still checks that the order belongs to the customer.
- **Countries.** A user-assigned ISO 3166 code (such as `ZZ`) is not a country; such an address is
  sent back to the model to correct, which catches region and country swapped.

Every rule is generic; none depends on a scenario. Invalid input raises `ToolFailure`, which the
model sees as a tool error it can fix.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from psa.domain import ActionName, Event, EventType
from psa.tools import ToolFailure

DELAY_UNITS = ("minutes", "hours", "days", "weeks")
MAX_DELAY = timedelta(days=366)
ORDER_ID = re.compile(r"\bord_[0-9A-Za-z]+\b")
ORDER_LINKED = frozenset({ActionName.CREATE_TICKET, ActionName.SCHEDULE_FOLLOW_UP})


def _user_assigned(code: str) -> bool:
    """ISO 3166-1 reserves AA, QM-QZ, XA-XZ and ZZ for private use: none is a country."""
    code = code.upper()
    return code in {"AA", "ZZ"} or (code[0] == "Q" and "M" <= code[1] <= "Z") or code[0] == "X"


def follow_up_time(raw: dict[str, Any], now: datetime) -> dict[str, Any]:
    """Replace `delay` or a local `due_at` + `time_zone` with an exact UTC `due_at`."""
    raw = dict(raw)
    delay = raw.pop("delay", None)
    zone_name = raw.pop("time_zone", None)
    if delay is not None:
        if raw.get("due_at"):
            raise ToolFailure("invalid_input", "give either `delay` or `due_at`, not both")
        raw["due_at"] = (now + _delay(delay)).isoformat()
        return raw
    due = raw.get("due_at")
    if zone_name is not None:
        if not isinstance(due, str) or not due:
            raise ToolFailure("invalid_input", "`time_zone` needs a local `due_at`")
        try:
            zone = ZoneInfo(str(zone_name))
        except (ZoneInfoNotFoundError, ValueError, OSError) as exc:  # OSError: a folder
            raise ToolFailure("invalid_input", f"unknown time zone {zone_name!r}") from exc
        try:
            local = datetime.fromisoformat(due)
        except ValueError as exc:
            raise ToolFailure("invalid_input", f"`due_at` is not a date and time: {due!r}") from exc
        if local.tzinfo is not None:
            raise ToolFailure(
                "invalid_input", "with `time_zone`, give `due_at` without a UTC offset"
            )
        raw["due_at"] = local.replace(tzinfo=zone).isoformat()
    elif isinstance(due, str) and due:
        try:
            parsed = datetime.fromisoformat(due.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ToolFailure("invalid_input", f"`due_at` is not a date and time: {due!r}") from exc
        if parsed.tzinfo is None:
            raise ToolFailure(
                "invalid_input",
                "`due_at` needs a time zone: use `delay` for a relative time, add `time_zone`, "
                "or give UTC with a trailing Z",
            )
    return raw


def _delay(delay: Any) -> timedelta:
    if not isinstance(delay, dict) or not delay:
        raise ToolFailure(
            "invalid_input", f"`delay` is an object with any of {', '.join(DELAY_UNITS)}"
        )
    unknown = set(delay) - set(DELAY_UNITS)
    if unknown:
        raise ToolFailure("invalid_input", f"`delay` has unknown units: {sorted(unknown)}")
    total = timedelta()
    for unit, value in delay.items():
        if (
            isinstance(value, bool)
            or not isinstance(value, int | float)
            or not math.isfinite(value)
            or value < 0
        ):
            raise ToolFailure("invalid_input", f"`delay.{unit}` must be a number of 0 or more")
        # Checked before building the timedelta, which overflows on huge values.
        if timedelta(**{unit: 1}) * min(value, 10**6) > MAX_DELAY:
            raise ToolFailure("invalid_input", "`delay` is more than a year")
        total += timedelta(**{unit: value})
    if total > MAX_DELAY:
        raise ToolFailure("invalid_input", "`delay` is more than a year")
    return total


def customer_orders(events: Iterable[Event]) -> list[str]:
    """Order ids the customer wrote in this conversation, in order of first mention."""
    seen: dict[str, None] = {}
    for event in events:
        if event.type is EventType.USER_MESSAGE:
            for match in ORDER_ID.findall(str(event.payload.get("text", ""))):
                seen.setdefault(match, None)
    return list(seen)


def linked_order(
    action: str, raw: dict[str, Any], events: Iterable[Event], exists: Any
) -> dict[str, Any]:
    """Fill a left-out `order_id` when the customer named exactly one existing order.

    `exists(order_id) -> bool` checks the system of record. An explicit `order_id`, even null,
    is kept: the model may mean "no order".
    """
    if action not in ORDER_LINKED or "order_id" in raw:
        return raw
    named = customer_orders(events)
    if len(named) != 1 or not exists(named[0]):
        return raw
    return {**raw, "order_id": named[0]}


def checked_address(action: str, raw: dict[str, Any]) -> dict[str, Any]:
    if action != ActionName.UPDATE_ADDRESS:
        return raw
    address = raw.get("new_address")
    if not isinstance(address, dict):
        return raw
    country = address.get("country")
    if isinstance(country, str) and len(country) == 2 and _user_assigned(country):
        region = address.get("region")
        raise ToolFailure(
            "invalid_input",
            f"`country` must be an ISO 3166-1 country code; {country!r} is not a country. "
            f"Check that `region` ({region!r}) and `country` are not swapped, using the "
            "customer's words.",
        )
    return raw


def prepare(
    action: str, raw: dict[str, Any], *, now: datetime, events: Iterable[Event], exists: Any
) -> dict[str, Any]:
    """All of the above, in a fixed order."""
    if action == ActionName.SCHEDULE_FOLLOW_UP:
        raw = follow_up_time(raw, now)
    raw = linked_order(action, raw, events, exists)
    return checked_address(action, raw)


def follow_up_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """The schedule_follow_up tool schema with `delay` and `time_zone` added."""
    schema = {**schema, "properties": dict(schema["properties"])}
    schema["required"] = [r for r in schema.get("required", []) if r != "due_at"]
    schema["properties"]["due_at"] = {
        **schema["properties"]["due_at"],
        "description": "An exact time, either UTC ending in Z or a local time together with "
        "`time_zone`. For a relative time ('in two hours', 'in 14 days') use `delay` instead.",
    }
    schema["properties"]["delay"] = {
        "type": "object",
        "description": "How long from now, as the customer said it, for example "
        '{"minutes": 90} or {"days": 14}. The system computes the time; prefer this for any '
        "relative time.",
        "properties": {unit: {"type": "number", "minimum": 0} for unit in DELAY_UNITS},
        "additionalProperties": False,
    }
    schema["properties"]["time_zone"] = {
        "type": "string",
        "description": "IANA time zone of a local `due_at`, for example 'America/Chicago'.",
    }
    return schema
