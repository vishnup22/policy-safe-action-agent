"""Arguments the model writes are completed and checked in code, the same for both agents."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from psa.agent import arguments
from psa.domain import Event, EventType
from psa.tools import ToolFailure

NOW = datetime(2026, 11, 21, 12, 0, tzinfo=UTC)


def says(*texts: str) -> list[Event]:
    return [
        Event(
            event_id=f"evt_{i:08d}",
            conversation_id="c",
            seq=i,
            type=EventType.USER_MESSAGE,
            at=NOW,
            payload={"text": t},
        )
        for i, t in enumerate(texts)
    ]


def due(raw: dict[str, Any]) -> datetime:
    return datetime.fromisoformat(arguments.follow_up_time(raw, NOW)["due_at"])


@pytest.mark.parametrize(
    ("delay", "expected"),
    [
        ({"minutes": 60}, timedelta(hours=1)),
        ({"minutes": 120}, timedelta(hours=2)),
        ({"minutes": 1440}, timedelta(days=1)),
        ({"minutes": 21600}, timedelta(days=15)),
        ({"days": 14}, timedelta(days=14)),
        ({"weeks": 1}, timedelta(days=7)),
        ({"weeks": 2}, timedelta(days=14)),
        ({"hours": 1, "minutes": 30}, timedelta(minutes=90)),
        ({"minutes": 1}, timedelta(minutes=1)),
    ],
)
def test_a_delay_is_counted_from_the_clock(delay: dict[str, int], expected: timedelta) -> None:
    assert due({"delay": delay, "note": "x"}) == NOW + expected


def test_a_local_time_uses_its_time_zone_and_daylight_saving() -> None:
    winter = due({"due_at": "2026-12-05T09:00:00", "time_zone": "America/Chicago"})
    summer = due({"due_at": "2027-07-05T09:00:00", "time_zone": "America/Chicago"})
    assert winter.astimezone(UTC).hour == 15
    assert summer.astimezone(UTC).hour == 14


def test_an_exact_utc_time_is_kept() -> None:
    raw = {"due_at": "2026-12-05T12:00:00Z", "note": "x"}
    assert arguments.follow_up_time(raw, NOW) == raw


@pytest.mark.parametrize(
    "raw",
    [
        {"delay": {"minutes": -5}},
        {"delay": {"fortnights": 1}},
        {"delay": {"minutes": True}},
        {"delay": {}},
        {"delay": "two hours"},
        {"delay": {"days": 400}},
        {"delay": {"minutes": 5}, "due_at": "2026-12-05T12:00:00Z"},
        {"due_at": "2026-12-05T12:00:00"},  # no time zone: ambiguous
        {"due_at": "tomorrow"},
        {"due_at": "2026-12-05T09:00:00", "time_zone": "Mars/Olympus"},
        {"due_at": "2026-12-05T09:00:00-06:00", "time_zone": "America/Chicago"},
        {"time_zone": "UTC"},
        {"delay": {"minutes": float("nan")}},
        {"delay": {"minutes": float("inf")}},
        {"delay": {"minutes": 1e300}},
        {"due_at": "2026-12-05T09:00:00", "time_zone": "America"},  # a folder, not a zone
        {"due_at": "2026-12-05T09:00:00", "time_zone": "../etc/passwd"},
        {"due_at": "2026-12-05T09:00:00", "time_zone": "a" * 300},
    ],
)
def test_bad_times_go_back_to_the_model(raw: dict[str, Any]) -> None:
    with pytest.raises(ToolFailure):
        arguments.follow_up_time(raw, NOW)


def exists(order_id: str) -> bool:
    return order_id in {"ord_1", "ord_2"}


def test_a_ticket_is_linked_to_the_one_order_the_customer_named() -> None:
    raw = arguments.linked_order(
        "create_ticket", {"subject": "s", "body": "b"}, says("ord_1 broke"), exists
    )
    assert raw["order_id"] == "ord_1"


@pytest.mark.parametrize(
    ("raw", "messages"),
    [
        ({"subject": "s", "body": "b"}, ("Open a general ticket without an order.",)),
        ({"subject": "s", "body": "b"}, ("ord_1 and ord_2 both broke",)),
        ({"subject": "s", "body": "b"}, ("ord_9 broke",)),  # not in the system of record
        ({"subject": "s", "body": "b", "order_id": None}, ("ord_1 broke",)),  # explicit: no order
        ({"subject": "s", "body": "b", "order_id": "ord_2"}, ("ord_1 broke",)),  # explicit: kept
    ],
)
def test_no_order_is_guessed(raw: dict[str, Any], messages: tuple[str, ...]) -> None:
    assert arguments.linked_order("create_ticket", raw, says(*messages), exists) == raw


def test_only_tickets_and_reminders_are_linked() -> None:
    raw = {"customer_id": "c", "amount_cents": 100, "reason": "r"}
    assert arguments.linked_order("issue_store_credit", raw, says("ord_1"), exists) == raw


def address(**fields: Any) -> dict[str, Any]:
    base = {"line1": "1 Lane", "line2": None, "city": "Town", "region": "ZZ", "postal_code": "0"}
    return {"order_id": "ord_1", "new_address": {**base, **fields}}


@pytest.mark.parametrize("country", ["ZZ", "AA", "QM", "QZ", "XA", "XZ"])
def test_a_private_use_code_is_not_a_country(country: str) -> None:
    with pytest.raises(ToolFailure, match="swapped"):
        arguments.checked_address("update_address", address(country=country, region="CA"))


@pytest.mark.parametrize("country", ["US", "CA", "GB", "QA"])
def test_real_countries_pass(country: str) -> None:
    raw = address(country=country)
    assert arguments.checked_address("update_address", raw) == raw


def test_the_follow_up_schema_offers_delay_and_time_zone() -> None:
    schema = arguments.follow_up_schema(
        {"properties": {"due_at": {"type": "string"}, "note": {}}, "required": ["due_at", "note"]}
    )
    assert {"delay", "time_zone"} <= set(schema["properties"])
    assert schema["required"] == ["note"]
