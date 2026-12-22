"""Console routes for running the business side: figures, objectives, runs and controls."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from psa.api.auth import create_operator
from psa.api.console import Admin, Console, Manager, Reviewer, Viewer
from psa.api.models import Model
from psa.autonomy import (
    AutonomousRunner,
    ObjectiveBusyError,
    ObjectiveConfig,
    Strategy,
    create_objective,
)
from psa.core.registry import domain_pack
from psa.decisioning.kpis import kpis
from psa.decisioning.learning import RANKERS
from psa.decisioning.outcomes import objective_result
from psa.executor.controls import ANY_ACTION
from psa.integrations.external import connect
from psa.integrations.shopify.client import ShopifyConfigError
from psa.policy import PolicyLoadError
from psa.privacy import ErasureBlockedError, erase_customer, opt_out_of_marketing
from psa.store import new_id
from psa.store.models import IdempotencyKeyRow, IdempotencyStatus
from psa.store.platform import (
    AccessLogRow,
    Autonomy,
    ConnectionMode,
    ConnectionRow,
    DeliveryStatus,
    ObjectiveRow,
    ObjectiveStatus,
    OperatorRole,
    OperatorRow,
    OperatorStatus,
    RunRow,
    RunStatus,
    SpendingLimitRow,
    TenantRow,
    WebhookDeliveryRow,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")


class KpiItem(Model):
    key: str
    label: str
    unit: Literal["cents", "share", "count"]
    better: Literal["up", "down"]
    value: float | None
    previous: float | None


class Overview(Model):
    kpis: list[KpiItem]
    days: int
    autonomy: Autonomy
    active_objectives: int
    running: int
    needs_attention: int = Field(description="Changes no automatic retry could finish")


class RunItem(Model):
    run_id: str
    objective_id: str
    conversation_id: str
    strategy: str
    mode: Autonomy
    status: RunStatus
    requested_by: str
    started_at: datetime
    finished_at: datetime | None
    usage: dict[str, Any]
    result: dict[str, Any]


class ObjectiveItem(Model):
    objective_id: str
    name: str
    metric: str
    target: float | None
    status: ObjectiveStatus
    config: ObjectiveConfig
    created_at: datetime
    last_run: RunItem | None


class GroupItem(Model):
    subjects: int
    conversion_rate: float
    margin_per_subject_cents: float


class ResultItem(Model):
    treated: GroupItem
    holdout: GroupItem
    lift_cents: float | None
    lift_low_cents: float | None
    lift_high_cents: float | None
    verdict: Literal["not_enough_data", "no_clear_effect", "better", "worse"]
    simulated: bool


class ObjectiveDetail(ObjectiveItem):
    result: ResultItem
    runs: list[RunItem]


class WorkflowItem(Model):
    name: str
    description: str
    metric: str


class ObjectiveOptions(Model):
    workflows: list[WorkflowItem]
    rankers: list[str]
    strategies: list[str]


class NewObjective(Model):
    name: str = Field(min_length=1, max_length=200)
    target: float | None = None
    config: ObjectiveConfig


class ObjectiveChange(Model):
    status: ObjectiveStatus


class RunRequest(Model):
    strategy: Strategy | None = None


class LimitItem(Model):
    action: str = Field(min_length=1, max_length=64)
    window_hours: int = Field(ge=1, le=24 * 366)
    max_cents: int | None = Field(default=None, ge=0)
    max_count: int | None = Field(default=None, ge=0)


class Controls(Model):
    autonomy: Autonomy
    paused_actions: list[str]
    policies: dict[str, str]
    limits: list[LimitItem]


class ControlsDetail(Controls):
    actions: list[str]


class ConnectionItem(Model):
    connection_id: str
    provider: str
    account: str
    mode: ConnectionMode
    synced_at: datetime | None
    waiting: int
    failed: int


class NewConnection(Model):
    account: str = Field(min_length=1, max_length=200)


class ConnectionChange(Model):
    mode: ConnectionMode


class OperatorItem(Model):
    operator_id: str
    username: str
    role: OperatorRole
    status: OperatorStatus
    created_at: datetime


class NewOperator(Model):
    username: str = Field(min_length=1, max_length=200)
    role: OperatorRole
    password: str = Field(min_length=12, max_length=200)


class OperatorChange(Model):
    role: OperatorRole
    status: OperatorStatus


class AccessItem(Model):
    operator_id: str
    action: str
    resource: str
    at: datetime


class OptOutItem(Model):
    customer_id: str


class ErasureItem(Model):
    customer_id: str
    conversations: int
    readable_messages: int


def _tenant(db: Session, console: Console, *, lock: bool = False) -> TenantRow:
    return db.get_one(TenantRow, console.operator.tenant_id, with_for_update=lock)


def _find[T](db: Session, model: type[T], key: str, what: str) -> T:
    row = db.get(model, key)
    if row is None:
        raise HTTPException(404, f"{what} not found")
    return row


# ------------------------------------------------------------------ figures


@router.get("/overview", response_model=Overview)
def overview(console: Viewer) -> Overview:
    days = 30
    with console.sessions() as db:

        def count(model: type[Any], *where: Any) -> int:
            return db.scalar(select(func.count()).select_from(model).where(*where)) or 0

        return Overview(
            kpis=[KpiItem.model_validate(k) for k in kpis(db, console.clock.now(), days=days)],
            days=days,
            autonomy=_tenant(db, console).autonomy,
            active_objectives=count(ObjectiveRow, ObjectiveRow.status == ObjectiveStatus.ACTIVE),
            running=count(RunRow, RunRow.status == RunStatus.RUNNING),
            needs_attention=count(
                IdempotencyKeyRow,
                IdempotencyKeyRow.status == IdempotencyStatus.IN_PROGRESS,
                IdempotencyKeyRow.next_attempt_at.is_(None),
            ),
        )


# ------------------------------------------------------------------ objectives and runs


def _objective(db: Session, row: ObjectiveRow) -> dict[str, Any]:
    last = db.scalars(
        select(RunRow)
        .where(RunRow.objective_id == row.objective_id)
        .order_by(RunRow.started_at.desc())
        .limit(1)
    ).one_or_none()
    return {
        "objective_id": row.objective_id,
        "name": row.name,
        "metric": row.metric,
        "target": row.target,
        "status": row.status,
        "config": ObjectiveConfig.model_validate(row.config),
        "created_at": row.created_at,
        "last_run": _run(last) if last else None,
    }


def _run(row: RunRow) -> RunItem:
    return RunItem.model_validate(row, from_attributes=True, extra="ignore")


@router.get("/objective-options", response_model=ObjectiveOptions)
def objective_options(console: Viewer) -> ObjectiveOptions:
    return ObjectiveOptions(
        workflows=[
            WorkflowItem(name=w.name, description=w.description, metric=w.metric)
            for w in domain_pack("growth").workflows.values()
        ],
        rankers=list(RANKERS),
        strategies=[s.value for s in Strategy],
    )


@router.get("/objectives", response_model=list[ObjectiveItem])
def objectives(console: Viewer) -> list[ObjectiveItem]:
    with console.sessions() as db:
        rows = db.scalars(select(ObjectiveRow).order_by(ObjectiveRow.created_at.desc())).all()
        return [ObjectiveItem(**_objective(db, row)) for row in rows]


@router.post("/objectives", response_model=ObjectiveItem, status_code=201)
def add_objective(body: NewObjective, console: Manager) -> ObjectiveItem:
    if body.config.ranker not in RANKERS:
        raise HTTPException(422, f"Unknown ranker '{body.config.ranker}'")
    if body.config.strategy not in {s.value for s in Strategy}:
        raise HTTPException(422, f"Unknown strategy '{body.config.strategy}'")
    try:
        console.platform.registry.latest(body.config.policy_set)
        with console.sessions.begin() as db:
            row = create_objective(
                db,
                console.clock,
                name=body.name,
                config=body.config,
                target=body.target,
                created_by=console.operator.operator_id,
            )
            console.record("objective.create", row.objective_id, db)
            return ObjectiveItem(**_objective(db, row))
    except (ValueError, KeyError, PolicyLoadError) as error:
        raise HTTPException(422, str(error)) from error


@router.get("/objectives/{objective_id}", response_model=ObjectiveDetail)
def objective(objective_id: str, console: Viewer) -> ObjectiveDetail:
    with console.sessions() as db:
        row = _find(db, ObjectiveRow, objective_id, "Objective")
        runs = db.scalars(
            select(RunRow)
            .where(RunRow.objective_id == objective_id)
            .order_by(RunRow.started_at.desc())
            .limit(20)
        ).all()
        return ObjectiveDetail(
            **_objective(db, row),
            result=ResultItem.model_validate(objective_result(db, objective_id)),
            runs=[_run(run) for run in runs],
        )


@router.post("/objectives/{objective_id}/status", response_model=ObjectiveItem)
def change_objective(objective_id: str, body: ObjectiveChange, console: Manager) -> ObjectiveItem:
    with console.sessions.begin() as db:
        row = _find(db, ObjectiveRow, objective_id, "Objective")
        row.status = body.status
        console.record(f"objective.{body.status.value}", objective_id, db)
        return ObjectiveItem(**_objective(db, row))


@router.post("/objectives/{objective_id}/runs", response_model=RunItem, status_code=202)
def start_run(
    objective_id: str, body: RunRequest, console: Manager, background: BackgroundTasks
) -> RunItem:
    runner: AutonomousRunner = console.platform.runner(console.operator.tenant_id)
    try:
        run_id = runner.start(
            objective_id, requested_by=console.operator.operator_id, strategy=body.strategy
        )
    except LookupError as error:
        raise HTTPException(404, "Objective not found") from error
    except ObjectiveBusyError as error:
        raise HTTPException(409, str(error)) from error
    console.record("run.start", run_id)
    background.add_task(_execute, runner, run_id)
    with console.sessions() as db:
        return _run(db.get_one(RunRow, run_id))


def _execute(runner: AutonomousRunner, run_id: str) -> None:
    try:
        runner.execute(run_id)
    except Exception:
        logger.exception("run %s failed", run_id)  # already recorded on the run itself


@router.post("/business-runs/{run_id}/stop", response_model=RunItem)
def stop_run(run_id: str, console: Manager) -> RunItem:
    try:
        console.platform.runner(console.operator.tenant_id).stop(run_id)
    except LookupError as error:
        raise HTTPException(404, "Run not found") from error
    console.record("run.stop", run_id)
    with console.sessions() as db:
        return _run(db.get_one(RunRow, run_id))


# ------------------------------------------------------------------ controls


def _known_actions() -> list[str]:
    return sorted({*domain_pack("ecommerce").actions, *domain_pack("growth").actions})


def _controls(db: Session, console: Console) -> ControlsDetail:
    row = _tenant(db, console)
    limits = db.scalars(
        select(SpendingLimitRow).order_by(SpendingLimitRow.action, SpendingLimitRow.window_hours)
    ).all()
    return ControlsDetail(
        autonomy=row.autonomy,
        paused_actions=sorted(row.settings.get("paused_actions", [])),
        policies=dict(row.policies),
        limits=[
            LimitItem(
                action=limit.action,
                window_hours=limit.window_hours,
                max_cents=limit.max_cents,
                max_count=limit.max_count,
            )
            for limit in limits
        ],
        actions=_known_actions(),
    )


@router.get("/controls", response_model=ControlsDetail)
def controls(console: Viewer) -> ControlsDetail:
    with console.sessions() as db:
        return _controls(db, console)


@router.post("/controls/stop", response_model=ControlsDetail)
def emergency_stop(console: Manager) -> ControlsDetail:
    """Switch autonomy off at once. Turning it back on needs an administrator."""
    with console.sessions.begin() as db:
        _tenant(db, console, lock=True).autonomy = Autonomy.OFF
        console.record("autonomy.off", "tenant", db)
        db.flush()
        return _controls(db, console)


@router.post("/controls", response_model=ControlsDetail)
def change_controls(body: Controls, console: Admin) -> ControlsDetail:
    unknown = {*body.paused_actions, *(limit.action for limit in body.limits)} - {
        *_known_actions(),
        ANY_ACTION,
    }
    if unknown or ANY_ACTION in body.paused_actions:
        raise HTTPException(422, f"Unknown actions: {', '.join(sorted(unknown)) or ANY_ACTION}")
    try:
        for policy_set, version in body.policies.items():
            console.platform.registry.get(policy_set, version)
    except (PolicyLoadError, KeyError) as error:
        raise HTTPException(422, str(error)) from error
    if len({(limit.action, limit.window_hours) for limit in body.limits}) != len(body.limits):
        raise HTTPException(422, "Two limits cover the same action and period")
    with console.sessions.begin() as db:
        row = _tenant(db, console, lock=True)
        before = _controls(db, console)
        row.autonomy = body.autonomy
        row.policies = body.policies
        row.settings = {**row.settings, "paused_actions": sorted(set(body.paused_actions))}
        for limit in db.scalars(select(SpendingLimitRow)):
            db.delete(limit)
        db.flush()
        db.add_all(
            SpendingLimitRow(limit_id=new_id("lim"), **limit.model_dump()) for limit in body.limits
        )
        for name in ("autonomy", "policies", "paused_actions", "limits"):
            if getattr(before, name) != getattr(body, name):
                value = getattr(body, name)
                console.record(f"controls.{name}", str(getattr(value, "value", value)), db)
        db.flush()
        return _controls(db, console)


# ------------------------------------------------------------------ connections


def _connection(db: Session, row: ConnectionRow) -> ConnectionItem:
    counts = dict(
        db.execute(
            select(WebhookDeliveryRow.status, func.count())
            .where(WebhookDeliveryRow.connection_id == row.connection_id)
            .group_by(WebhookDeliveryRow.status)
        )
        .tuples()
        .all()
    )
    return ConnectionItem(
        connection_id=row.connection_id,
        provider=row.provider,
        account=row.account,
        mode=row.mode,
        synced_at=row.synced_at,
        waiting=counts.get(DeliveryStatus.RECEIVED, 0),
        failed=counts.get(DeliveryStatus.FAILED, 0),
    )


@router.get("/connections", response_model=list[ConnectionItem])
def connections(console: Viewer) -> list[ConnectionItem]:
    with console.sessions() as db:
        rows = db.scalars(select(ConnectionRow).order_by(ConnectionRow.created_at)).all()
        return [_connection(db, row) for row in rows]


@router.post("/connections", response_model=ConnectionItem, status_code=201)
def add_connection(body: NewConnection, console: Admin) -> ConnectionItem:
    """Starts read-only. Credentials come from the server's environment, never from here."""
    try:
        with console.sessions.begin() as db:
            row = connect(
                db,
                console.clock,
                body.account,
                credentials=console.platform.external.shopify.credentials,
            )
            console.record("connection.create", row.account, db)
            return _connection(db, row)
    except ShopifyConfigError as error:
        raise HTTPException(422, str(error)) from error
    except IntegrityError as error:
        raise HTTPException(409, "This store is already connected") from error


@router.post("/connections/{connection_id}/mode", response_model=ConnectionItem)
def change_connection(connection_id: str, body: ConnectionChange, console: Admin) -> ConnectionItem:
    with console.sessions.begin() as db:
        row = _find(db, ConnectionRow, connection_id, "Connection")
        row.mode = body.mode
        console.record(f"connection.{body.mode.value}", row.account, db)
        return _connection(db, row)


# ------------------------------------------------------------------ people


@router.get("/operators", response_model=list[OperatorItem])
def operators(console: Admin) -> list[OperatorItem]:
    with console.sessions() as db:
        rows = db.scalars(select(OperatorRow).order_by(OperatorRow.username)).all()
        return [_operator(row) for row in rows]


def _operator(row: OperatorRow) -> OperatorItem:
    return OperatorItem.model_validate(row, from_attributes=True, extra="ignore")


@router.post("/operators", response_model=OperatorItem, status_code=201)
def add_operator(body: NewOperator, console: Admin) -> OperatorItem:
    try:
        with console.sessions.begin() as db:
            row = create_operator(
                db, console.clock, body.username, body.role, password=body.password
            )
            console.record("operator.create", row.operator_id, db)
            return _operator(row)
    except IntegrityError as error:
        raise HTTPException(409, "This username is taken") from error


@router.post("/operators/{operator_id}", response_model=OperatorItem)
def change_operator(operator_id: str, body: OperatorChange, console: Admin) -> OperatorItem:
    if operator_id == console.operator.operator_id:
        # Otherwise the last administrator could lock everyone out.
        raise HTTPException(409, "Ask another administrator to change your own account")
    with console.sessions.begin() as db:
        row = _find(db, OperatorRow, operator_id, "Operator")
        row.role, row.status = body.role, body.status
        row.token_epoch += 1  # their open sessions end now
        console.record(f"operator.{body.status.value}", f"{operator_id} {body.role.value}", db)
        return _operator(row)


@router.get("/access-log", response_model=list[AccessItem])
def access_log(console: Admin) -> list[AccessItem]:
    with console.sessions() as db:
        rows = db.scalars(select(AccessLogRow).order_by(AccessLogRow.id.desc()).limit(200)).all()
        return [
            AccessItem(operator_id=r.operator_id, action=r.action, resource=r.resource, at=r.at)
            for r in rows
        ]


@router.post("/customers/{customer_id}/opt-out", response_model=OptOutItem)
def opt_out(customer_id: str, console: Reviewer) -> OptOutItem:
    """The customer asked for no more marketing. Only their own later sign-up undoes it."""
    try:
        with console.sessions.begin() as db:
            opt_out_of_marketing(db, console.clock, customer_id)
            console.record("customer.opt_out", customer_id, db)
    except LookupError as error:
        raise HTTPException(404, "Customer not found") from error
    return OptOutItem(customer_id=customer_id)


@router.post("/customers/{customer_id}/erase", response_model=ErasureItem)
def erase(customer_id: str, console: Admin) -> ErasureItem:
    """Irreversible."""
    try:
        with console.sessions.begin() as db:
            result = erase_customer(db, console.clock, customer_id)
            console.record("customer.erase", customer_id, db)
    except LookupError as error:
        raise HTTPException(404, "Customer not found") from error
    except ErasureBlockedError as error:
        raise HTTPException(409, str(error)) from error
    return ErasureItem.model_validate(result)
