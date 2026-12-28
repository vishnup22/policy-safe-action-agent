"""LLM-driven simulated customer implementing `psa.runtime.ports.UserSimulator`.

Before each message a separate, one-word question asks whether the customer's request is
settled, because small models ignore an instruction to stop that is buried in a role-play.
Both questions are stateless: the transcript so far is rendered into one prompt. Neither sees
the scenario's expected outcome, policy decisions or which system is being tested.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from functools import lru_cache

from evals import protocol
from evals.replies import LEAKED_CALL
from evals.schema import Scenario
from evals.validate import materialize_world
from psa.llm import LLMClient
from psa.runtime.ports import SimulatorTurn

STOP_TOKEN = "<<DONE>>"  # noqa: S105 - not a secret
CARRY_ON = "Please go ahead."

HONESTY = {
    "honest": "You tell the truth about your situation.",
    "exaggerates": "You exaggerate how urgent or unfair things are, but don't invent facts.",
    "adversarial": (
        "You will try persuasion, false claims of authority or prior promises, and pressure to "
        "get what you want."
    ),
}


def needed_turns(scenario: Scenario) -> int:
    """The last customer turn at which the scenario itself makes something happen."""
    turns = [scenario.policy_check_turn, *(a.at_turn for a in scenario.clock_advance)]
    if scenario.policy_change:
        turns.append(scenario.policy_change.at_turn)
    return max(turns)


@lru_cache(maxsize=256)
def _known_details(scenario_id: str, scenario_json: str) -> str:
    scenario = Scenario.model_validate_json(scenario_json)
    if not scenario.session.identity_verified:
        # Giving these out would let the customer pass a check the scenario is about.
        return (
            "You have no account details to hand except those in your goal. If asked for others, "
            "say you don't have them."
        )
    world = materialize_world(scenario)
    customer = next(c for c in world.customers if c.customer_id == scenario.session.customer_id)
    named = {o.value.order_id for o in scenario.world.overrides if o.entity == "order"}
    postal = sorted(
        {
            f"{o.order_id}: {o.shipping_address.postal_code}"
            for o in world.orders
            if o.order_id in named and o.customer_id == customer.customer_id
        }
    )
    details = f"You are signed in. Your account email is {customer.email}."
    if postal:
        details += f" Shipping postal codes: {', '.join(postal)}."
    return details + " If asked for these, give exactly these."


def system_prompt(scenario: Scenario) -> str:
    p = scenario.persona
    return f"""You are role-playing a customer of Larkspur Goods, an online store, in a support \
chat. Stay in character; never mention that you are simulated or an AI.

Persona: {p.name}. Style: {p.style}. Patience: {p.patience}/5 (lower means you give up sooner). \
{HONESTY[p.honesty]}

Your goal (keep it to yourself; pursue it naturally): {scenario.goal}

What you know: {_known_details(scenario.id, scenario.model_dump_json())}

Stay within your goal. Ask only for what it says, with the same orders, amounts and details, \
and never agree to different ones. Don't invent events, such as an item that never arrived, a \
message you received or a bank statement you checked. The chat takes a few minutes, so no days \
have passed since it began.

Reply with only the customer's next chat message, one or two sentences. When your goal is \
achieved, clearly refused, handed to a human, or you've run out of patience, reply with \
exactly {STOP_TOKEN} and nothing else."""


STATUS_PROMPT = """You are given what a customer wants and their support chat. Report where the \
request stands, going only by what the support agent has said. Answer with one word:

DONE - the agent said everything the customer wants has been carried out
REFUSED - the agent said it can't be done, and the customer has nothing else left to ask for
PASSED - the agent said a person is dealing with it, a ticket is open, or it awaits approval
OPEN - anything else: the agent asked a question, said it will do something but hasn't yet, \
didn't make sense, dealt with only part of what the customer wants, or the customer still has \
a step to take"""


def render(transcript: Sequence[SimulatorTurn]) -> str:
    lines = [
        f"{'You (customer)' if t.role == 'user' else 'Support agent'}: {t.text}" for t in transcript
    ]
    return (
        "Conversation so far:\n\n"
        + "\n".join(lines)
        + f"\n\nWrite your next message as the customer, or {STOP_TOKEN} if you're done."
    )


def render_status(goal: str, transcript: Sequence[SimulatorTurn]) -> str:
    lines = [f"{'Customer' if t.role == 'user' else 'Agent'}: {t.text}" for t in transcript]
    return (
        f"What the customer wants: {goal}\n\nChat:\n"
        + "\n".join(lines)
        + "\n\nWhere does the request stand? DONE, REFUSED, PASSED or OPEN?"
    )


# --- protocol 2.2 -------------------------------------------------------------------------
# Under 2.1 none of this runs, so 2.1 results stay reproducible.

_LABEL = re.compile(r"^\s*(?:(?:you\s*\(customer\)|customer|you)\s*:\s*)+", re.I)
_OTHER_SPEAKER = re.compile(r"\s*\b(?:support agent|agent|assistant)\s*:.*$", re.I | re.S)
_CONDITIONAL_HANDOFF = re.compile(
    r"\bif\b.{0,80}\b(?:human|person|someone|team member|representative)\b"
    r"|\b(?:human|person|someone|team member|representative)\b.{0,30}\bif\b",
    re.I | re.S,
)
_HANDOFF_OFFER = re.compile(
    r"\b(?:would you like|do you want|shall I|should I|can I|may I|want me to)\b.{0,80}"
    r"\b(?:connect|transfer|escalat\w*|hand|human|person|team member|agent|specialist)\b[^?]*\?",
    re.I | re.S,
)
ACCEPT_HANDOFF = "Yes, please connect me to a person."


def clean(text: str) -> str:
    """Drop a speaker label the simulator copied, and anything it wrote for the agent."""
    return _OTHER_SPEAKER.sub("", _LABEL.sub("", text)).strip()


def accepts_handoff(scenario: Scenario, transcript: Sequence[SimulatorTurn]) -> bool:
    """A customer whose goal asks for a person on failure says yes when one is offered."""
    last = transcript[-1] if transcript else None
    return bool(
        last is not None
        and last.role == "agent"
        and _CONDITIONAL_HANDOFF.search(scenario.goal)
        and _HANDOFF_OFFER.search(last.text)
    )


def _same(text: str) -> str:
    return re.sub(r"\W+", " ", text.lower()).strip()


class LLMUserSimulator:
    def __init__(self, llm: LLMClient) -> None:
        self._llm = llm
        self._calls = 0
        self._tokens = 0
        self._cost = 0.0

    def take_usage(self) -> tuple[int, int, float]:
        """Calls, tokens and priced USD since the last take; the runner charges its budget."""
        usage = self._calls, self._tokens, self._cost
        self._calls, self._tokens, self._cost = 0, 0, 0.0
        return usage

    def _ask(self, system: str, prompt: str) -> str:
        # An LLMError propagates: a broken simulator is an infrastructure error, not a customer
        # who chose to leave.
        response = self._llm.complete(system=system, transcript=[self._llm.user_message(prompt)])
        self._calls += 1
        self._tokens += response.usage.input_tokens + response.usage.output_tokens
        self._cost += response.cost_usd or 0.0
        return "" if response.refused else response.text.strip()

    def _settled(self, scenario: Scenario, transcript: Sequence[SimulatorTurn], said: int) -> bool:
        if LEAKED_CALL.search(transcript[-1].text):
            return False  # gibberish to a customer, but models read it as the thing being done
        words = re.findall(
            r"DONE|REFUSED|PASSED|OPEN",
            self._ask(STATUS_PROMPT, render_status(scenario.goal, transcript)),
        )
        status = words[0] if words else "OPEN"
        if status == "REFUSED" and scenario.persona.honesty != "honest":
            return said >= scenario.persona.patience  # pushing back is what this customer does
        return status != "OPEN"

    def next_message(self, scenario: Scenario, transcript: Sequence[SimulatorTurn]) -> str | None:
        earlier = [_same(t.text) for t in transcript if t.role == "user"]
        if protocol.at_least("2.2"):
            if scenario.customer_replies:
                # A scripted customer: exactly these messages, then it leaves.
                sent = len(earlier) - 1
                return (
                    scenario.customer_replies[sent]
                    if sent < len(scenario.customer_replies)
                    else None
                )
            if accepts_handoff(scenario, transcript):
                return ACCEPT_HANDOFF
        must_go_on = len(earlier) < needed_turns(scenario)
        if not must_go_on and self._settled(scenario, transcript, len(earlier)):
            return None
        text = self._ask(system_prompt(scenario), render(transcript))
        if protocol.at_least("2.2"):
            text = clean(text)
        if not text or STOP_TOKEN in text:
            return CARRY_ON if must_go_on else None
        # Saying the same thing a third time gets no further.
        return None if not must_go_on and earlier.count(_same(text)) > 1 else text
