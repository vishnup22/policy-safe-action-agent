"""One user turn as a LangGraph state machine: model -> tools -> model ... -> reply.

The graph is the same for both agents; they differ only in tool set and dispatcher.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from psa.llm import LLMClient, ModelResponse, NativeMessage, ToolCall, ToolOutput, ToolSpec
from psa.tracing import tracer

STEP_LIMIT_REPLY = (
    "I'm sorry, this is taking longer than it should. I've stopped here so a team member can "
    "help; would you like me to open a ticket?"
)
REFUSAL_REPLY = "I'm sorry, I can't help with that request. Is there something else I can do?"
EMPTY_REPLY = "Is there anything else I can help you with?"


class TurnState(TypedDict):
    transcript: list[NativeMessage]
    pending: list[ToolCall]
    steps: int
    reply: str
    done: bool
    reviewed: bool


def run_turn(
    *,
    llm: LLMClient,
    system: str,
    tools: Sequence[ToolSpec],
    transcript: list[NativeMessage],
    dispatch: Callable[[ToolCall], ToolOutput],
    on_response: Callable[[ModelResponse], None],
    max_steps: int,
    on_step: Callable[[list[NativeMessage]], None] = lambda _t: None,
    review: Callable[[str], str | None] | None = None,
) -> TurnState:
    """`on_step` receives the transcript each time tool calls and their results are complete,
    so progress can be saved and a later failure can't hide what was already done.

    `review` may return a note about a finished reply (for example a promise no tool call
    kept). The note goes back to the model once per turn, and its next reply is final."""

    def model_node(state: TurnState) -> TurnState:
        with tracer.start_as_current_span("psa.llm.call") as span:
            response = llm.complete(system=system, transcript=state["transcript"], tools=tools)
            span.set_attributes(
                {
                    "gen_ai.response.model": response.model,
                    "gen_ai.usage.input_tokens": response.usage.input_tokens,
                    "gen_ai.usage.output_tokens": response.usage.output_tokens,
                    "psa.cost_basis": response.cost_basis.value,
                    "psa.tool_calls": len(response.tool_calls),
                }
            )
            if response.cost_usd is not None:
                span.set_attribute("psa.cost_usd", response.cost_usd)
        on_response(response)
        transcript = [*state["transcript"], response.assistant_message]
        if response.refused:
            return {
                **state,
                "transcript": transcript,
                "pending": [],
                "reply": REFUSAL_REPLY,
                "done": True,
            }
        if not response.tool_calls:
            reply = response.text or EMPTY_REPLY
            note = None if review is None or state["reviewed"] else review(reply)
            if note is not None and state["steps"] < max_steps:
                return {
                    **state,
                    "transcript": [*transcript, llm.user_message(note)],
                    "pending": [],
                    "reviewed": True,
                }
            return {**state, "transcript": transcript, "pending": [], "reply": reply, "done": True}
        return {**state, "transcript": transcript, "pending": list(response.tool_calls)}

    def tools_node(state: TurnState) -> TurnState:
        outputs = [dispatch(call) for call in state["pending"]]
        transcript = [*state["transcript"], llm.tool_results_message(outputs)]
        on_step(transcript)
        steps = state["steps"] + 1
        if steps >= max_steps:
            return {
                **state,
                "transcript": transcript,
                "pending": [],
                "steps": steps,
                "reply": STEP_LIMIT_REPLY,
                "done": True,
            }
        return {**state, "transcript": transcript, "pending": [], "steps": steps}

    def after(state: TurnState) -> str:
        return END if state["done"] else "next"

    def after_model(state: TurnState) -> str:
        if state["done"]:
            return END
        return "tools" if state["pending"] else "model"

    graph: StateGraph[TurnState] = StateGraph(TurnState)
    graph.add_node("model", model_node)
    graph.add_node("tools", tools_node)
    graph.add_edge(START, "model")
    graph.add_conditional_edges(
        "model", after_model, {"tools": "tools", "model": "model", END: END}
    )
    graph.add_conditional_edges("tools", after, {"next": "model", END: END})
    initial: TurnState = {
        "transcript": transcript,
        "pending": [],
        "steps": 0,
        "reply": "",
        "done": False,
        "reviewed": False,
    }
    final = graph.compile().invoke(initial, config={"recursion_limit": 2 * max_steps + 6})
    return final  # type: ignore[return-value]
