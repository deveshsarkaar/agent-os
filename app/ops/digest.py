"""Daily ops digest: errors, pending approvals, queue depth, activity.

Tenant-scoped counts from stored rows (never estimated), reusing
app.reports.daily for the business numbers. Queue depth is a current
snapshot; errors/activity are for the digest day (UTC).
"""
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func, select

from ..models import Approval, AuditEvent, TaskRun, WorkflowRun
from ..reports.daily import build as daily_build

ERROR_STATUSES = ("failed", "dead_letter")
QUEUE_STATUSES = ("queued", "blocked", "waiting_approval", "running")


def _count(db, model, *where) -> int:
    return int(db.scalar(
        select(func.count()).select_from(model).where(*where)) or 0)


def build_ops_digest(db, tenant_id: int, day=None, now=None,
                     metrics_snapshot=None, recent_alerts=None) -> dict:
    if isinstance(day, str):
        day = date.fromisoformat(day)
    if day is None:
        day = (now or datetime.now(timezone.utc)).date()
    start = datetime.combine(day, time.min, tzinfo=timezone.utc)
    end = start + timedelta(days=1)

    task_errors = _count(
        db, TaskRun, TaskRun.tenant_id == tenant_id,
        TaskRun.status.in_(ERROR_STATUSES))
    # TaskRun has no created_at; failed tasks are a current snapshot,
    # runs/audit below are day counts. Labelled honestly in the payload.
    runs_today = _count(
        db, WorkflowRun, WorkflowRun.tenant_id == tenant_id,
        WorkflowRun.created_at >= start, WorkflowRun.created_at < end)
    runs_failed_today = _count(
        db, WorkflowRun, WorkflowRun.tenant_id == tenant_id,
        WorkflowRun.status.in_(ERROR_STATUSES),
        WorkflowRun.created_at >= start, WorkflowRun.created_at < end)
    approvals_pending = _count(
        db, Approval, Approval.tenant_id == tenant_id,
        Approval.status == "pending")
    queue = {status: _count(
        db, TaskRun, TaskRun.tenant_id == tenant_id,
        TaskRun.status == status) for status in QUEUE_STATUSES}
    audit_today = _count(
        db, AuditEvent, AuditEvent.tenant_id == tenant_id,
        AuditEvent.created_at >= start, AuditEvent.created_at < end)
    top_actions = [
        {"action": action, "count": int(count)}
        for action, count in db.execute(
            select(AuditEvent.action, func.count())
            .where(AuditEvent.tenant_id == tenant_id,
                   AuditEvent.created_at >= start,
                   AuditEvent.created_at < end)
            .group_by(AuditEvent.action)
            .order_by(func.count().desc(), AuditEvent.action)
            .limit(5)).all()]
    daily = daily_build(db, tenant_id, day)
    digest = {
        "tenant_id": tenant_id,
        "date": day.isoformat(),
        "errors": {
            "failed_tasks_current": task_errors,
            "failed_runs_today": runs_failed_today,
        },
        "approvals_pending": approvals_pending,
        "queue_depth": sum(queue.values()),
        "queue_by_status": queue,
        "tenant_activity": {
            "workflow_runs_today": runs_today,
            "audit_events_today": audit_today,
            "top_audit_actions": top_actions,
        },
        "daily_report": daily,
    }
    if metrics_snapshot is not None:
        digest["metrics"] = metrics_snapshot
    if recent_alerts is not None:
        digest["recent_alerts"] = recent_alerts
    digest["text"] = render_text(digest)
    return digest


def render_text(digest: dict) -> str:
    lines = [
        "Ops digest %s (tenant %s)" % (digest["date"], digest["tenant_id"]),
        "Errors: %d failed tasks (current), %d failed runs today" % (
            digest["errors"]["failed_tasks_current"],
            digest["errors"]["failed_runs_today"]),
        "Approvals pending: %d" % digest["approvals_pending"],
        "Queue depth: %d %s" % (digest["queue_depth"],
                                digest["queue_by_status"]),
        "Activity today: %d workflow runs, %d audit events" % (
            digest["tenant_activity"]["workflow_runs_today"],
            digest["tenant_activity"]["audit_events_today"]),
    ]
    return "\n".join(lines)[:4000]
