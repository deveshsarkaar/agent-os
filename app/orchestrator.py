"""Durable, idempotent task execution.

State lives in the database, not in process memory: a worker restart re-claims only
tasks whose lease expired, and idempotency keys stop duplicate side effects.
"""
import json
import uuid
from datetime import timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import Approval, EventOutbox, TaskRun, WorkflowRun, utcnow

MAX_ATTEMPTS = 3
LEASE_SECONDS = 60

WORKFLOWS: Dict[str, List[str]] = {
    "outreach": ["research", "qualify", "draft", "send"],
}

APPROVAL_STEPS = {"send"}


def publish(db: Session, tenant_id: int, kind: str, payload: Dict[str, Any]) -> None:
    db.add(EventOutbox(tenant_id=tenant_id, kind=kind, payload=json.dumps(payload, ensure_ascii=False)))


def enqueue(db: Session, tenant_id: int, workflow_key: str, payload: Dict[str, Any],
            idempotency_key: Optional[str] = None) -> WorkflowRun:
    key = idempotency_key or uuid.uuid4().hex
    existing = db.scalar(select(WorkflowRun).where(
        WorkflowRun.tenant_id == tenant_id, WorkflowRun.idempotency_key == key))
    if existing:
        return existing
    run = WorkflowRun(tenant_id=tenant_id, workflow_key=workflow_key, idempotency_key=key,
                      payload=json.dumps(payload, ensure_ascii=False), status="running")
    db.add(run)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return db.scalar(select(WorkflowRun).where(
            WorkflowRun.tenant_id == tenant_id, WorkflowRun.idempotency_key == key))
    steps = WORKFLOWS.get(workflow_key, [])
    for index, step in enumerate(steps):
        db.add(TaskRun(run_id=run.id, tenant_id=tenant_id, step=step,
                       idempotency_key="%s:%s" % (key, step), status="queued" if index == 0 else "blocked"))
    publish(db, tenant_id, "run.started", {"run_id": run.id, "workflow": workflow_key})
    db.commit()
    return run


def _claimable(db: Session) -> Optional[TaskRun]:
    now = utcnow()
    return db.scalar(select(TaskRun).where(
        (TaskRun.status == "queued") |
        ((TaskRun.status == "running") & (TaskRun.lease_until < now))
    ).order_by(TaskRun.id).limit(1))


def claim(db: Session) -> Optional[TaskRun]:
    task = _claimable(db)
    if task is None:
        return None
    task.status = "running"
    task.attempts += 1
    task.lease_until = utcnow() + timedelta(seconds=LEASE_SECONDS)
    db.commit()
    return task


def complete(db: Session, task: TaskRun, result: Dict[str, Any]) -> None:
    task.status = "completed"
    task.result = json.dumps(result, ensure_ascii=False)
    task.lease_until = None
    run = db.get(WorkflowRun, task.run_id)
    next_task = db.scalar(select(TaskRun).where(
        TaskRun.run_id == task.run_id, TaskRun.status == "blocked").order_by(TaskRun.id).limit(1))
    if next_task is not None:
        next_task.status = "queued"
    elif run is not None:
        run.status = "completed"
    publish(db, task.tenant_id, "task.completed", {"run_id": task.run_id, "step": task.step})
    db.commit()


def fail(db: Session, task: TaskRun, error: str) -> None:
    task.error = error[:2000]
    if task.attempts >= MAX_ATTEMPTS:
        task.status = "dead_letter"
        run = db.get(WorkflowRun, task.run_id)
        if run is not None:
            run.status = "failed"
        publish(db, task.tenant_id, "task.dead_letter", {"run_id": task.run_id, "step": task.step})
    else:
        # exponential backoff via a short lease instead of a sleep in the worker
        task.status = "queued"
        task.lease_until = utcnow() + timedelta(seconds=2 ** task.attempts)
    db.commit()


def request_approval(db: Session, task: TaskRun, reason: str) -> Approval:
    approval = Approval(tenant_id=task.tenant_id, run_id=task.run_id, task_id=task.id, reason=reason)
    task.status = "waiting_approval"
    db.add(approval)
    publish(db, task.tenant_id, "approval.requested",
            {"run_id": task.run_id, "task_id": task.id, "reason": reason})
    db.commit()
    return approval


def decide(db: Session, tenant_id: int, run_key: str, approve: bool, actor: str) -> bool:
    run = db.scalar(select(WorkflowRun).where(
        WorkflowRun.tenant_id == tenant_id, WorkflowRun.idempotency_key == run_key))
    if run is None:
        return False
    approval = db.scalar(select(Approval).where(
        Approval.run_id == run.id, Approval.status == "pending").order_by(Approval.id.desc()))
    if approval is None:
        send_task = db.scalar(select(TaskRun).where(
            TaskRun.run_id == run.id, TaskRun.step.in_(APPROVAL_STEPS)).order_by(TaskRun.id.desc()))
        if send_task is None or send_task.status not in ("queued", "waiting_approval", "blocked"):
            return False
        approval = Approval(tenant_id=tenant_id, run_id=run.id, task_id=send_task.id,
                            reason="Approval required before %s" % send_task.step)
        db.add(approval)
        db.flush()
    approval.status = "approved" if approve else "rejected"
    approval.decided_by = actor
    approval.decided_at = utcnow()
    task = db.get(TaskRun, approval.task_id) if approval.task_id else None
    if task is not None:
        task.status = "queued" if approve else "cancelled"
    if not approve:
        run.status = "cancelled"
    publish(db, tenant_id, "approval.decided", {"run_id": run.id, "approved": approve})
    db.commit()
    return True
