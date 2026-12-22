"""Assigns options to subjects. Every strategy, with or without a model, acts through this.

For each subject: skip it if it was already treated, hold a random share out, drop every
option policy wouldn't allow, and only then let something choose. The choice is recorded
before it is carried out, and carried out as an ordinary proposal.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from psa.autonomy.budget import Meter
from psa.core.registry import DomainPack, domain_pack, idempotency_key
from psa.core.workflow import DO_NOTHING, Option, Subject, Workflow
from psa.domain import ActionIntent, DecisionOutcome, EventType
from psa.executor import ActionService, ExecutionStatus, Submission
from psa.store import new_id
from psa.store.platform import TreatmentRow
from psa.tools.context import Workspace

HOLDOUT = "holdout"


@dataclass(frozen=True)
class Candidate:
    """A subject with the options policy allows right now. Doing nothing is always one."""

    workflow: str
    subject: Subject
    options: tuple[Option, ...]
    holdout: bool = False
    """Gets nothing, for comparison. Record it with `hold_out` when its turn comes."""

    def option(self, option_id: str) -> Option:
        for option in self.options:
            if option.id == option_id:
                return option
        raise KeyError(f"option '{option_id}' isn't allowed for {self.subject.key}")


@dataclass(frozen=True)
class Applied:
    subject_key: str
    option: str
    status: str
    """nothing | executed | pending | awaiting_approval | shadowed | refused | failed | taken"""
    detail: str | None = None


@dataclass
class Allocator:
    ws: Workspace
    service: ActionService
    meter: Meter
    objective_id: str
    run_id: str
    holdout_rate: float
    shadow: bool

    @property
    def pack(self) -> DomainPack:
        return domain_pack(self.ws.policy.domain)

    def candidates(self, workflow: Workflow, limit: int) -> list[Candidate]:
        """Untreated subjects in order, with their allowed options or marked as holdouts."""
        with self.ws.open() as ctx:
            # Look further than `limit`, because many subjects may already be treated.
            found = workflow.find(ctx.db, ctx.clock.now(), limit * 10)
            treated = set(
                ctx.db.scalars(
                    select(TreatmentRow.subject_key).where(
                        TreatmentRow.objective_id == self.objective_id,
                        TreatmentRow.subject_key.in_([self._key(workflow, s) for s in found]),
                    )
                )
            )
        result: list[Candidate] = []
        for subject in [s for s in found if self._key(workflow, s) not in treated][:limit]:
            if self._held_out(workflow, subject):
                result.append(Candidate(workflow.name, subject, (DO_NOTHING,), holdout=True))
            else:
                result.append(Candidate(workflow.name, subject, self._allowed(subject)))
        return result

    def hold_out(self, candidate: Candidate) -> None:
        """Record a holdout. Only when treated subjects around it are reached too: a run that
        ends early must not leave the holdout group with subjects nobody would have treated.
        """
        assert candidate.holdout
        self._record(
            candidate,
            DO_NOTHING,
            ranker=HOLDOUT,
            propensity=self.holdout_rate,
            holdout=True,
        )

    def skip(self, candidate: Candidate, *, ranker: str) -> None:
        """Record that a subject was offered to a model that never chose for it."""
        self._record(candidate, DO_NOTHING, ranker=ranker, propensity=1.0)

    def apply(
        self,
        candidate: Candidate,
        option_id: str,
        *,
        ranker: str,
        propensity: float,
        justification: str = "chosen by ranking",
    ) -> Applied:
        """Record the choice, then propose its action. Unknown options raise KeyError."""
        if candidate.holdout:
            raise KeyError(f"{candidate.subject.key} is a holdout")
        option = candidate.option(option_id)
        key = candidate.subject.key
        if option.args is not None:
            self.meter.charge(actions=1, cost_cents=option.cost_cents)
        intent = self._intent(candidate.subject, option, justification) if option.args else None
        if not self._record(candidate, option, ranker=ranker, propensity=propensity, intent=intent):
            return Applied(key, option.id, "taken", "already assigned")
        if intent is None:
            return Applied(key, option.id, "nothing")
        submission = self.service.submit(self.ws, intent, shadow=self.shadow)
        return Applied(key, option.id, *_status(submission))

    # ------------------------------------------------------------------ helpers

    def _key(self, workflow: Workflow | str, subject: Subject) -> str:
        name = workflow if isinstance(workflow, str) else workflow.name
        return f"{name}:{subject.key}"

    def _held_out(self, workflow: Workflow, subject: Subject) -> bool:
        """Fixed per objective and subject, so a retried run makes the same assignment."""
        seed = f"{self.objective_id}|{self._key(workflow, subject)}".encode()
        draw = int.from_bytes(hashlib.sha256(seed).digest()[:8]) / 2**64
        return draw < self.holdout_rate

    def _intent(self, subject: Subject, option: Option, justification: str) -> ActionIntent:
        assert option.args is not None
        spec = self.pack.actions[str(getattr(option.args, "action"))]  # noqa: B009
        return ActionIntent(
            intent_id=f"int_{secrets.token_hex(8)}",
            conversation_id=self.ws.conversation_id,
            customer_id=subject.customer_id,
            args=option.args,
            justification=justification[:1000] or "(none given)",
            proposed_at=self.ws.clock.now(),
            idempotency_key=idempotency_key(
                f"{self.objective_id}|{subject.key}", spec, option.args
            ),
        )

    def _allowed(self, subject: Subject) -> tuple[Option, ...]:
        acting = [o for o in subject.options if o.args is not None]
        decisions = self.service.preview(self.ws, [self._intent(subject, o, "") for o in acting])
        possible = {DecisionOutcome.ALLOW, DecisionOutcome.REQUIRE_APPROVAL}
        allowed = [o for o, d in zip(acting, decisions, strict=True) if d.outcome in possible]
        return (DO_NOTHING, *allowed)

    def _record(
        self,
        candidate: Candidate,
        option: Option,
        *,
        ranker: str,
        propensity: float,
        holdout: bool = False,
        intent: ActionIntent | None = None,
    ) -> bool:
        """Log the choice and claim the subject. False if another run already has it."""
        subject, now = candidate.subject, self.ws.clock.now()
        with self.ws.open() as ctx:
            if not self.shadow:
                claimed = ctx.db.execute(
                    insert(TreatmentRow)
                    .values(
                        treatment_id=new_id("trt"),
                        objective_id=self.objective_id,
                        run_id=self.run_id,
                        subject_key=self._key(candidate.workflow, subject),
                        customer_id=subject.customer_id,
                        option=option.id,
                        holdout=holdout,
                        ranker=ranker,
                        propensity=propensity,
                        context=subject.context,
                        idempotency_key=intent.idempotency_key if intent else None,
                        assigned_at=now,
                    )
                    .on_conflict_do_nothing(constraint="uq_treatments_subject")
                    .returning(TreatmentRow.treatment_id)
                ).scalar_one_or_none()
                if claimed is None:
                    return False
            payload: dict[str, Any] = {
                "subject": self._key(candidate.workflow, subject),
                "option": option.id,
                "allowed": [o.id for o in candidate.options],
                "holdout": holdout,
                "ranker": ranker,
                "propensity": round(propensity, 6),
            }
            ctx.log.append(
                self.ws.conversation_id, EventType.OPTION_SELECTED, at=now, payload=payload
            )
        return True


def _status(submission: Submission) -> tuple[str, str | None]:
    if submission.shadowed:
        return "shadowed", None
    if submission.approval_id is not None:
        return "awaiting_approval", submission.approval_id
    execution = submission.execution
    if execution is None:
        assert submission.decision is not None
        return "refused", ", ".join(map(str, submission.decision.reason_codes))
    if execution.status is ExecutionStatus.FAILED:
        return "failed", execution.error_code
    if execution.status is ExecutionStatus.PENDING:
        return "pending", None
    return "executed", None
