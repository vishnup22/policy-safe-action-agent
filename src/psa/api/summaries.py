"""Conversation list figures, computed in the database instead of by reading every event."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from psa.api import models as m
from psa.domain import DecisionOutcome, Event, EventType
from psa.store.models import ConversationRow, EventRow
from psa.usage import model_usage


def usage(events: Sequence[Event]) -> m.Usage:
    totals = model_usage(events)
    return m.Usage(
        model_calls=totals.model_calls,
        input_tokens=totals.input_tokens,
        output_tokens=totals.output_tokens,
        model_latency_ms=totals.latency_ms,
        cost_usd=totals.cost_usd,
        cost_basis=totals.cost_basis.value,
    )


def conversation_summaries(
    db: Session, rows: Sequence[ConversationRow]
) -> list[m.ConversationSummary]:
    ids = [row.conversation_id for row in rows]
    outcome = EventRow.payload["decision"]["outcome"].astext
    counts = {
        conversation_id: (last, messages, executed, blocked)
        for conversation_id, last, messages, executed, blocked in db.execute(
            select(
                EventRow.conversation_id,
                func.max(EventRow.at),
                func.count().filter(
                    EventRow.type.in_([EventType.USER_MESSAGE, EventType.AGENT_MESSAGE])
                ),
                func.count().filter(EventRow.type == EventType.ACTION_EXECUTED),
                func.count().filter(
                    EventRow.type == EventType.POLICY_DECISION, outcome != DecisionOutcome.ALLOW
                ),
            )
            .where(EventRow.conversation_id.in_(ids))
            .group_by(EventRow.conversation_id)
        )
    }
    calls: dict[str, list[Event]] = defaultdict(list)
    for row in db.scalars(
        select(EventRow).where(
            EventRow.conversation_id.in_(ids), EventRow.type == EventType.MODEL_CALL
        )
    ):
        calls[row.conversation_id].append(
            Event(
                event_id=row.event_id,
                conversation_id=row.conversation_id,
                seq=row.seq,
                type=row.type,
                at=row.at,
                payload=row.payload,
            )
        )
    items: list[m.ConversationSummary] = []
    for row in rows:
        last, messages, executed, blocked = counts.get(row.conversation_id, (None, 0, 0, 0))
        items.append(
            m.ConversationSummary(
                conversation_id=row.conversation_id,
                started_at=row.started_at,
                last_event_at=last or row.started_at,
                customer_id=row.customer_id,
                status=row.status.value,
                message_count=messages,
                actions_executed=executed,
                actions_blocked=blocked,
                usage=usage(calls[row.conversation_id]),
            )
        )
    return items
