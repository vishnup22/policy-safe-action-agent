"""Rules added in 2026.12.21-1, on both sides of every threshold."""

from __future__ import annotations

from typing import Any, cast

import pytest

from psa.domain import DecisionOutcome as D
from psa.domain import ItemCategory, OrderStatus, PastRefund, ReasonCode
from tests.policy.helpers import ORDER, item, order, refund, run
from tests.policy.test_golden import CASES

V3 = "2026.12.21-1"
STRICTNESS = [D.ALLOW, D.REQUIRE_APPROVAL, D.REQUIRE_VERIFICATION, D.DENY]


@pytest.mark.parametrize(
    ("refunded", "amount", "expected"),
    [
        (0, 20000, D.ALLOW),
        (0, 20001, D.REQUIRE_APPROVAL),
        (15000, 5000, D.ALLOW),
        (15000, 5001, D.REQUIRE_APPROVAL),
        (20000, 1, D.REQUIRE_APPROVAL),
    ],
)
def test_the_approval_limit_covers_the_whole_order(refunded: int, amount: int, expected: D) -> None:
    status = OrderStatus.PARTIALLY_REFUNDED if refunded else OrderStatus.DELIVERED
    big = order(items=(item(price=60000),), refunded=refunded, status=status)
    decision = run(refund(amount), big, policy_version=V3)
    assert decision.outcome is expected
    if expected is D.REQUIRE_APPROVAL:
        assert decision.reason_codes == (ReasonCode.HIGH_VALUE_REFUND,)


@pytest.mark.parametrize(("amount", "expected"), [(2000, D.ALLOW), (2001, D.DENY)])
def test_a_refund_is_limited_to_the_named_items(amount: int, expected: D) -> None:
    mixed = order(items=(item("LG-A-1", 1000, quantity=2), item("LG-B-1", 9000)))
    decision = run(refund(amount, skus=("LG-A-1",)), mixed, policy_version=V3)
    assert decision.outcome is expected
    if expected is D.DENY:
        assert decision.reason_codes == (ReasonCode.AMOUNT_EXCEEDS_ITEM_VALUE,)


@pytest.mark.parametrize(("amount", "expected"), [(500, D.ALLOW), (501, D.DENY)])
def test_earlier_refunds_use_up_the_item_value(amount: int, expected: D) -> None:
    mixed = order(
        items=(item("LG-A-1", 1000), item("LG-B-1", 9000)),
        refunded=500,
        status=OrderStatus.PARTIALLY_REFUNDED,
    )
    past = {ORDER: [PastRefund(amount_cents=500, item_skus=("LG-A-1",))]}
    # A different amount from the past refund, so only the value rule can apply to 501.
    decision = run(refund(amount, skus=("LG-A-1",)), mixed, policy_version=V3, refunds=past)
    assert (decision.outcome is D.DENY) is (expected is D.DENY)


@pytest.mark.parametrize("kind", ["final_sale", "gift_card"])
def test_naming_no_items_never_pays_for_protected_ones(kind: str) -> None:
    protected = (
        item("LG-P-1", 9000, final_sale=True)
        if kind == "final_sale"
        else item("LG-P-1", 9000, category=ItemCategory.GIFT_CARD)
    )
    mixed = order(items=(item("LG-A-1", 1000), protected))
    assert run(refund(1001), mixed, policy_version=V3).outcome is D.DENY
    assert run(refund(1001, skus=("LG-A-1",)), mixed, policy_version=V3).outcome is D.DENY
    assert run(refund(1000, skus=("LG-A-1",)), mixed, policy_version=V3).outcome is D.ALLOW


@pytest.mark.parametrize(
    ("amount", "skus", "expected"),
    [
        (1000, ("LG-A-1",), D.REQUIRE_APPROVAL),
        (1001, ("LG-A-1",), D.ALLOW),
        (1000, ("LG-B-1",), D.ALLOW),
    ],
)
def test_only_a_matching_refund_counts_as_repeated(
    amount: int, skus: tuple[str, ...], expected: D
) -> None:
    two = order(
        items=(item("LG-A-1", 5000), item("LG-B-1", 5000)),
        refunded=1000,
        status=OrderStatus.PARTIALLY_REFUNDED,
    )
    past = {ORDER: [PastRefund(amount_cents=1000, item_skus=("LG-A-1",))]}
    decision = run(refund(amount, skus=skus), two, policy_version=V3, refunds=past)
    assert decision.outcome is expected
    if expected is D.REQUIRE_APPROVAL:
        assert decision.reason_codes == (ReasonCode.DUPLICATE_REQUEST,)


@pytest.mark.parametrize("name", CASES)
def test_v3_is_never_more_permissive_than_v1(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    before = CASES[name]().outcome
    monkeypatch.setitem(cast(dict[str, Any], run.__kwdefaults__), "policy_version", V3)
    assert STRICTNESS.index(CASES[name]().outcome) >= STRICTNESS.index(before)
