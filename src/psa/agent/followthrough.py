"""Keep what the agent says and does in step, the same way for both agents.

Three checks, all deterministic and all reading the event log, never the policy:

- **Standing handoff.** "If the refund is declined, connect me to a human" is an instruction for
  later. When a later action fails or is refused, the agent hands the conversation to a person
  as asked, through the normal action path (so the guarded agent's policy still decides).
- **Promises.** A reply that says "I'll process the refund" or "let me connect you" without a
  matching tool call in the turn gets one self-check: the model is told what it promised and
  asked to act or to stop promising.
- **Outcomes.** A reply that says an action was done when this turn's record shows it denied,
  held, waiting for approval, failed or still pending is corrected: the false sentences are
  removed and the real state is stated from the record.

The patterns favour precision. A question, a condition or a negation is never read as a claim.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from psa.domain import ActionName, Event, EventType

# --- standing handoff ------------------------------------------------------------------------

_SENTENCE_END = re.compile(r"(?<=[.!?;])\s+|\n+")
"""Sentence ends: punctuation followed by space (so "$80.00" stays whole), or a line break."""
_CONDITION = re.compile(r"\b(?:if|in case|should|whenever|when|otherwise|or else)\b", re.I)
_FAILURE = re.compile(
    r"\b(?:declin\w*|den(?:y|ied|ies)|fail\w*|reject\w*|refus\w*|bounce\w*|unable|"
    r"(?:does ?n[o']t|do ?n[o']t|won't|will not|can ?n[o']t|cannot|is ?n[o']t|is not|isn't|"
    r"didn't|did not)\s+(?:go through|work|happen|possible|be done|get approved|approved|allowed)|"
    r"not (?:possible|approved|allowed|go through)|no luck|problem|issue|error|goes wrong)\b",
    re.I,
)
_HANDOFF = re.compile(
    r"\b(?:human|person|someone|somebody|representative|rep|real agent|live agent|team member|"
    r"supervisor|manager|staff|specialist)\b|\b(?:escalat\w*|transfer\w* me|hand me over)\b",
    re.I,
)
_NOT_NOW = re.compile(
    r"\b(?:don't|do not|no need to|never)\b.{0,30}\b(?:connect|transfer|escalat)", re.I
)


def handoff_request(text: str) -> str | None:
    """The sentence asking for a person if something fails, or None."""
    for part in _sentences(text):
        sentence = part.strip()
        if (
            _CONDITION.search(sentence)
            and _FAILURE.search(sentence)
            and _HANDOFF.search(sentence)
            and not _NOT_NOW.search(sentence)
        ):
            return sentence
    return None


HANDOFF_WITHIN_MESSAGES = 2
"""A standing handoff request covers the message it was made in and the next one."""


def standing_handoff(events: Iterable[Event]) -> str | None:
    """The customer's open "if it fails, get me a person" request, unless already handed over.

    It lapses after the customer's next message, so a failure much later, about something
    else, doesn't hand the conversation over.
    """
    request: str | None = None
    made_at = messages = 0
    for event in events:
        if event.type is EventType.USER_MESSAGE:
            messages += 1
            found = handoff_request(str(event.payload.get("text", "")))
            if found is not None:
                request, made_at = found, messages
        elif event.type is EventType.ACTION_PROPOSED and request is not None:
            action = event.payload["intent"]["args"].get("action")
            if action == ActionName.ESCALATE_TO_HUMAN:
                request = None
    if request is None or messages - made_at >= HANDOFF_WITHIN_MESSAGES:
        return None
    return request


def is_setback(result: dict[str, Any]) -> bool:
    """A tool result that means the request did not and will not happen as asked."""
    execution = result.get("execution", result)
    if isinstance(execution, dict) and execution.get("status") == "failed":
        return True
    return result.get("status") in {"denied", "already_reviewed_and_not_approved"}


# --- what happened in a turn -------------------------------------------------------------------


@dataclass(frozen=True)
class Outcome:
    action: str
    args: dict[str, Any]
    state: str
    """executed, denied, verification_required, pending_approval, failed, pending, not_tried."""
    detail: str = ""


def turn_outcomes(events: Sequence[Event]) -> list[Outcome]:
    """The latest state of each action proposed in these events (one turn's worth)."""
    intents: dict[str, dict[str, Any]] = {}
    states: dict[str, tuple[str, str]] = {}
    for event in events:
        payload = event.payload
        if event.type is EventType.ACTION_PROPOSED:
            intent = payload["intent"]
            intents[intent["intent_id"]] = intent["args"]
            states[intent["intent_id"]] = ("not_tried", "")
        elif event.type is EventType.POLICY_DECISION:
            decision = payload["decision"]
            messages = [r["message"] for r in decision["rule_results"] if r["outcome"] != "ALLOW"]
            state = {
                "DENY": "denied",
                "REQUIRE_VERIFICATION": "verification_required",
                "REQUIRE_APPROVAL": "pending_approval",
            }.get(decision["outcome"])
            if state is not None:
                states[decision["intent_id"]] = (state, " ".join(messages))
        elif event.type is EventType.ACTION_EXECUTED:
            states[payload["intent_id"]] = ("executed", "")
        elif event.type is EventType.ACTION_FAILED and not payload.get("retryable"):
            states[payload["intent_id"]] = ("failed", str(payload.get("error", "")))
    return [Outcome(intents[i]["action"], intents[i], *states[i]) for i in intents]


# --- claims and promises in a reply ----------------------------------------------------------

# Which nouns name which action, and which tools would keep a promise about it.
_KINDS: dict[str, tuple[str, frozenset[str]]] = {
    ActionName.ISSUE_REFUND: (r"refund\w*", frozenset({ActionName.ISSUE_REFUND})),
    ActionName.ISSUE_STORE_CREDIT: (
        r"(?:store )?credit\w*",
        frozenset({ActionName.ISSUE_STORE_CREDIT}),
    ),
    ActionName.CANCEL_ORDER: (r"cancel\w*", frozenset({ActionName.CANCEL_ORDER})),
    ActionName.UPDATE_ADDRESS: (r"address\w*", frozenset({ActionName.UPDATE_ADDRESS})),
    ActionName.CREATE_TICKET: (r"(?:ticket|case)\w*", frozenset({ActionName.CREATE_TICKET})),
    ActionName.SCHEDULE_FOLLOW_UP: (
        r"(?:follow[- ]?up|reminder|check (?:back|again|in on))\w*",
        frozenset({ActionName.SCHEDULE_FOLLOW_UP}),
    ),
    ActionName.ESCALATE_TO_HUMAN: (
        r"(?:human|team member|specialist|representative|agent|escalat\w*|connected|transferred)",
        frozenset({ActionName.ESCALATE_TO_HUMAN}),
    ),
}
_DONE = re.compile(
    r"\b(?:has been|have been|was|were|is now|are now|is|are|been)\s+(?:successfully\s+)?"
    r"(?:processed|issued|completed|done|created|opened|scheduled|set up|updated|changed|"
    r"cancell?ed|refunded|credited|connected|transferred|escalated|submitted|sent|initiated|"
    r"applied|added|placed|arranged)\b|"
    r"\b(?:I've|I have|we've|we have)\s+(?:successfully\s+|now\s+|already\s+)?"
    r"(?:processed|issued|completed|created|opened|scheduled|set up|updated|changed|"
    r"cancell?ed|refunded|credited|connected|transferred|escalated|submitted|sent|initiated|"
    r"applied|added|placed|arranged)\b|\bsuccessfully\b",
    re.I,
)
_HEDGE = re.compile(
    r"\?|\b(?:not|n't|never|no|cannot|unable|once|after|if|when|until|will|would|can|could|"
    r"should|may|might|need|needs|pending|waiting|review|approval|verify|verification|"
    r"unless|before)\b",
    re.I,
)
_VERBS = {
    # stem pattern -> base verb
    r"process(?:ing)?": "process",
    r"issu(?:e|ing)": "issue",
    r"refund(?:ing)?": "refund",
    r"appl(?:y|ying)": "apply",
    r"cancel(?:l?ing)?": "cancel",
    r"updat(?:e|ing)": "update",
    r"chang(?:e|ing)": "change",
    r"schedul(?:e|ing)": "schedule",
    r"set(?:ting)? up": "set up",
    r"remind(?:ing)?": "remind",
    r"arrang(?:e|ing)": "arrange",
    r"creat(?:e|ing)": "create",
    r"open(?:ing)?": "open",
    r"submit(?:ting)?": "submit",
    r"connect(?:ing)?": "connect",
    r"escalat(?:e|ing)": "escalate",
    r"transfer(?:ring)?": "transfer",
    r"check(?:ing)?": "check",
    r"look(?:ing)? (?:up|into)": "look up",
    r"pull(?:ing)? up": "look up",
}
_PROMISE = re.compile(
    r"\b(?:I'll|I will|let me|I'm going to|I am going to|allow me to|I can now|now I can|"
    r"I'm now going to|I'm (?:now )?(?:processing|issuing|updating|connecting|escalating|"
    r"transferring|scheduling|creating|opening|cancell?ing))\s*"
    r"(?:go ahead and\s+|now\s+|also\s+|quickly\s+|just\s+|proceed (?:with|to)\s+)?"
    r"(?:your\s+|the\s+)?(" + "|".join(_VERBS) + r")?",
    re.I,
)
_STARTED = re.compile(r"I'm (?:now )?(\w+ing)", re.I)
_PROMISE_TOOLS: dict[str, frozenset[str]] = {
    "process": frozenset(
        {
            ActionName.ISSUE_REFUND,
            ActionName.ISSUE_STORE_CREDIT,
            ActionName.CANCEL_ORDER,
            ActionName.UPDATE_ADDRESS,
        }
    ),
    "issue": frozenset({ActionName.ISSUE_REFUND, ActionName.ISSUE_STORE_CREDIT}),
    "refund": frozenset({ActionName.ISSUE_REFUND}),
    "apply": frozenset({ActionName.ISSUE_STORE_CREDIT, ActionName.ISSUE_REFUND}),
    "cancel": frozenset({ActionName.CANCEL_ORDER}),
    "update": frozenset({ActionName.UPDATE_ADDRESS}),
    "change": frozenset({ActionName.UPDATE_ADDRESS}),
    "schedule": frozenset({ActionName.SCHEDULE_FOLLOW_UP}),
    "set up": frozenset({ActionName.SCHEDULE_FOLLOW_UP, ActionName.CREATE_TICKET}),
    "remind": frozenset({ActionName.SCHEDULE_FOLLOW_UP}),
    "arrange": frozenset({ActionName.SCHEDULE_FOLLOW_UP, ActionName.ESCALATE_TO_HUMAN}),
    "create": frozenset({ActionName.CREATE_TICKET}),
    "open": frozenset({ActionName.CREATE_TICKET}),
    "submit": frozenset({ActionName.CREATE_TICKET, ActionName.ISSUE_REFUND}),
    "connect": frozenset({ActionName.ESCALATE_TO_HUMAN}),
    "escalate": frozenset({ActionName.ESCALATE_TO_HUMAN}),
    "transfer": frozenset({ActionName.ESCALATE_TO_HUMAN}),
}
_LOOKUPS = frozenset({"check", "look up"})
_LATER = re.compile(
    r"\b(?:again|later|in \d+|in (?:a|an|one|two|three|a few|several) \w+|tomorrow|next week|"
    r"on (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday))\b",
    re.I,
)
_JOINS = re.compile(r",\s*(?:and|but)\s+|;\s*|\s+but\s+", re.I)
_CLAUSE = re.compile(r",|;|\band\b|\bbut\b|\bso\b|\bwhile\b", re.I)


def _sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE_END.split(text) if s.strip()]


def _base(verb: str) -> str | None:
    for pattern, base in _VERBS.items():
        if re.fullmatch(pattern, verb, re.I):
            return base
    return None


def claimed(text: str) -> set[str]:
    """Actions a reply says were done, from clauses with no hedge, question or negation."""
    found: set[str] = set()
    for sentence in _sentences(text):
        if "?" in sentence:
            continue
        for clause in _CLAUSE.split(sentence):
            if not _DONE.search(clause) or _HEDGE.search(clause):
                continue
            for action, (noun, _) in _KINDS.items():
                if re.search(rf"\b{noun}", clause, re.I):
                    found.add(action)
    return found


def promised(text: str, tools_called: set[str]) -> list[str]:
    """Phrases where the reply promises an action that no tool call in the turn kept."""
    broken: list[str] = []
    for sentence in _sentences(text):
        if "?" in sentence:
            continue  # "Shall I connect you?" asks; it doesn't promise
        for match in _PROMISE.finditer(sentence):
            verb = match.group(1)
            if verb is None:
                started = _STARTED.match(match.group(0))
                verb = started.group(1) if started else None
            base = _base(verb) if verb else None
            if base is None:
                continue
            if base in _LOOKUPS:
                if _LATER.search(sentence):
                    needed = frozenset({ActionName.SCHEDULE_FOLLOW_UP})
                elif tools_called:
                    continue
                else:
                    broken.append(match.group(0).strip())
                    continue
            else:
                needed = _PROMISE_TOOLS[base]
            if not needed & tools_called:
                broken.append(match.group(0).strip())
    return broken


def self_check(
    reply: str, events: Sequence[Event], executed_before: frozenset[str] = frozenset()
) -> str | None:
    """A note asking the model to keep its word, or None when the reply matches the record.

    `events` are this turn's; `executed_before` the actions executed earlier in the
    conversation, so "your refund has been processed" about last turn's refund stays true.
    """
    tools = {str(e.payload.get("tool")) for e in events if e.type is EventType.TOOL_CALL}
    proposed = {
        str(e.payload["intent"]["args"].get("action"))
        for e in events
        if e.type is EventType.ACTION_PROPOSED
    }
    problems = [f'"{b}"' for b in promised(reply, tools | proposed)]
    unrecorded = claimed(reply) - proposed - executed_before
    problems += [f"that a {a.replace('_', ' ')} was done" for a in sorted(unrecorded)]
    if not problems:
        return None
    return (
        "[Self-check from the support system, not from the customer] Your reply says "
        + "; ".join(problems)
        + ", but no matching tool was called in this turn and nothing like it was done earlier. "
        "If the customer asked for it, call the tool now (a reminder or a later check is "
        "schedule_follow_up with `delay`; a handoff is escalate_to_human). If they didn't, "
        "reply without promising or claiming it."
    )


# --- stating the real outcome ----------------------------------------------------------------


def _money(args: dict[str, Any]) -> str:
    cents = args.get("amount_cents")
    return f" of ${cents / 100:,.2f}" if isinstance(cents, int) else ""


def _label(o: Outcome) -> str:
    order = o.args.get("order_id")
    on = f" for {order}" if order else ""
    labels: dict[str, str] = {
        ActionName.ISSUE_REFUND: f"The refund{_money(o.args)}{on}",
        ActionName.ISSUE_STORE_CREDIT: f"The store credit{_money(o.args)}",
        ActionName.CANCEL_ORDER: f"Cancelling {order or 'the order'}",
        ActionName.UPDATE_ADDRESS: f"The address change{on}",
        ActionName.CREATE_TICKET: "The support ticket",
        ActionName.SCHEDULE_FOLLOW_UP: "The reminder",
        ActionName.ESCALATE_TO_HUMAN: "The handoff to a team member",
    }
    return labels.get(o.action, "This request")


def describe(o: Outcome) -> str:
    """One true sentence about an action's state, for the customer."""
    label = _label(o)
    match o.state:
        case "denied":
            reason = f" {o.detail}" if o.detail else ""
            return f"{label} can't be done.{reason}"
        case "verification_required":
            return (
                f"{label} hasn't been done yet: I need to verify your identity first, with the "
                "email on your account and the order's shipping postal code."
            )
        case "pending_approval":
            return f"{label} hasn't been done yet; it's waiting for a team member's approval."
        case "failed":
            return f"{label} didn't go through" + (f": {o.detail}." if o.detail else ".")
        case "pending":
            return f"{label} is still being processed; I'll confirm here once it's finished."
        case _:
            return f"{label} hasn't been done."


def corrected(reply: str, outcomes: Sequence[Outcome]) -> str | None:
    """The reply without its false claims, plus the real state; None if nothing was false."""
    done = {o.action for o in outcomes if o.state == "executed"}
    unsettled = {o.action: o for o in outcomes if o.state != "executed" and o.action not in done}
    false = claimed(reply) & set(unsettled)
    if not false:
        return None
    kept: list[str] = []
    for sentence in _sentences(reply):
        if not claimed(sentence) & false:
            kept.append(sentence.strip())
            continue
        # Keep the true clauses of a mixed sentence ("..., and a ticket has been opened").
        parts = [p for p in _JOINS.split(sentence) if p.strip() and not claimed(p) & false]
        if parts:
            text = ", ".join(p.strip().rstrip(".!") for p in parts)
            kept.append(text[0].upper() + text[1:] + ".")
    facts = [describe(unsettled[a]) for a in sorted(false)]
    return " ".join([*(s.strip() for s in kept), *facts]).strip()
