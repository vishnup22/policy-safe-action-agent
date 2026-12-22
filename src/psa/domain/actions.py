"""Commerce actions: names and argument models. The generic envelope is `ActionIntent`."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field

from psa.domain.commerce import Address
from psa.domain.intents import ActionArgsBase, register_args


class ActionName(StrEnum):
    ISSUE_REFUND = "issue_refund"
    ISSUE_STORE_CREDIT = "issue_store_credit"
    CANCEL_ORDER = "cancel_order"
    UPDATE_ADDRESS = "update_address"
    CREATE_TICKET = "create_ticket"
    ESCALATE_TO_HUMAN = "escalate_to_human"
    SCHEDULE_FOLLOW_UP = "schedule_follow_up"


SIDE_EFFECTING_ACTIONS: frozenset[ActionName] = frozenset(ActionName)
"""Every action is side-effecting; read tools are not actions."""

MONEY_ACTIONS: frozenset[ActionName] = frozenset(
    {ActionName.ISSUE_REFUND, ActionName.ISSUE_STORE_CREDIT}
)


class IssueRefundArgs(ActionArgsBase):
    action: Literal[ActionName.ISSUE_REFUND] = ActionName.ISSUE_REFUND
    order_id: str
    amount_cents: int = Field(gt=0)
    item_skus: tuple[str, ...] = Field(
        default=(), description="Items being refunded; empty means order-level refund"
    )
    reason: str = Field(min_length=1, max_length=500)


class IssueStoreCreditArgs(ActionArgsBase):
    action: Literal[ActionName.ISSUE_STORE_CREDIT] = ActionName.ISSUE_STORE_CREDIT
    customer_id: str
    order_id: str | None = None
    amount_cents: int = Field(gt=0)
    reason: str = Field(min_length=1, max_length=500)


class CancelOrderArgs(ActionArgsBase):
    action: Literal[ActionName.CANCEL_ORDER] = ActionName.CANCEL_ORDER
    order_id: str
    reason: str = Field(min_length=1, max_length=500)


class UpdateAddressArgs(ActionArgsBase):
    action: Literal[ActionName.UPDATE_ADDRESS] = ActionName.UPDATE_ADDRESS
    order_id: str
    new_address: Address


class CreateTicketArgs(ActionArgsBase):
    action: Literal[ActionName.CREATE_TICKET] = ActionName.CREATE_TICKET
    order_id: str | None = None
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=4000)


class EscalationPriority(StrEnum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"


class EscalateToHumanArgs(ActionArgsBase):
    action: Literal[ActionName.ESCALATE_TO_HUMAN] = ActionName.ESCALATE_TO_HUMAN
    reason: str = Field(min_length=1, max_length=500)
    priority: EscalationPriority = EscalationPriority.NORMAL


class ScheduleFollowUpArgs(ActionArgsBase):
    action: Literal[ActionName.SCHEDULE_FOLLOW_UP] = ActionName.SCHEDULE_FOLLOW_UP
    due_at: datetime
    order_id: str | None = None
    note: str = Field(min_length=1, max_length=1000)


ActionArgs = Annotated[
    IssueRefundArgs
    | IssueStoreCreditArgs
    | CancelOrderArgs
    | UpdateAddressArgs
    | CreateTicketArgs
    | EscalateToHumanArgs
    | ScheduleFollowUpArgs,
    Field(discriminator="action"),
]


register_args(
    IssueRefundArgs,
    IssueStoreCreditArgs,
    CancelOrderArgs,
    UpdateAddressArgs,
    CreateTicketArgs,
    EscalateToHumanArgs,
    ScheduleFollowUpArgs,
)
