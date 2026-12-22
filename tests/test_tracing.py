"""Spans for a guarded turn, model usage totals, and exporter configuration."""

from collections.abc import Iterator

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from psa.clock import SimulatedClock
from psa.domain import CostBasis, Event, EventType, SystemUnderTest
from psa.llm import Step
from psa.tracing import configure_tracing
from psa.usage import ModelUsage, model_usage
from tests.agent.conftest import Shop, harness, propose
from tests.agent.conftest import sessions as sessions
from tests.agent.conftest import shop as shop
from tests.policy.helpers import NOW
from tests.store.conftest import pg_engine, schemas  # noqa: F401

EXPORTER = InMemorySpanExporter()
_provider = TracerProvider()
_provider.add_span_processor(SimpleSpanProcessor(EXPORTER))
trace.set_tracer_provider(_provider)


@pytest.fixture
def spans() -> Iterator[InMemorySpanExporter]:
    EXPORTER.clear()
    yield EXPORTER
    EXPORTER.clear()


def by_name(finished: tuple[ReadableSpan, ...], name: str) -> list[ReadableSpan]:
    return [s for s in finished if s.name == name]


@pytest.mark.db
def test_guarded_refund_turn_is_traced(
    shop: Shop,
    spans: InMemorySpanExporter,
) -> None:
    oid = shop.order(delivered_days_ago=10)
    h = harness(
        shop,
        SystemUnderTest.GUARDED,
        [
            propose("issue_refund", order_id=oid, amount_cents=500, reason="broken"),
            Step(text="Done."),
        ],
    )
    h.runtime.handle_user_message(h.conversation_id, "refund please")

    finished = spans.get_finished_spans()
    (turn,) = by_name(finished, "psa.turn")
    assert turn.attributes is not None
    assert turn.attributes["psa.conversation_id"] == h.conversation_id
    assert turn.attributes["psa.system"] == "guarded"
    assert turn.attributes["psa.model_calls"] == 2
    assert turn.attributes["gen_ai.usage.input_tokens"] == 200

    (decision,) = by_name(finished, "psa.policy.decide")
    assert decision.attributes is not None
    assert decision.attributes["psa.decision"] == "ALLOW"
    assert decision.attributes["psa.action"] == "issue_refund"

    (execution,) = by_name(finished, "psa.execute")
    assert execution.attributes is not None
    assert execution.attributes["psa.execution.status"] == "executed"

    (tool,) = by_name(finished, "psa.tool")
    assert tool.attributes is not None
    assert tool.attributes["psa.tool"] == "propose_action"
    assert tool.attributes["psa.tool.ok"] is True

    assert len(by_name(finished, "psa.llm.call")) == 2
    trace_ids = {s.context.trace_id for s in finished if s.context is not None}
    assert len(trace_ids) == 1


def test_model_usage_sums_model_call_events() -> None:
    clock = SimulatedClock(NOW)

    def event(seq: int, kind: EventType, payload: dict[str, object]) -> Event:
        return Event(
            event_id=f"evt_{seq:08d}",
            conversation_id="conv_1",
            seq=seq,
            type=kind,
            at=clock.now(),
            payload=payload,
        )

    events = [
        event(0, EventType.USER_MESSAGE, {"text": "hi"}),
        event(
            1,
            EventType.MODEL_CALL,
            {"input_tokens": 100, "output_tokens": 20, "latency_ms": 1500.5, "cost_usd": 0.001},
        ),
        event(
            2,
            EventType.MODEL_CALL,
            {"input_tokens": 300, "output_tokens": 40, "latency_ms": 900.25, "cost_usd": 0.002},
        ),
    ]
    assert model_usage(events) == ModelUsage(
        model_calls=2,
        input_tokens=400,
        output_tokens=60,
        latency_ms=2400.75,
        cost_usd=0.003,
        cost_basis=CostBasis.TOKEN_PRICE,
    )
    assert model_usage([]) == ModelUsage()


def test_configure_tracing_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PSA_TRACE_EXPORTER", raising=False)
    assert configure_tracing("psa-test") is False
    monkeypatch.setenv("PSA_TRACE_EXPORTER", "zipkin")
    with pytest.raises(ValueError, match="console or otlp"):
        configure_tracing("psa-test")
