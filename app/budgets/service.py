"""Budget service: monthly usage counts and the spend check before a run.

Usage is counted from the rows that already exist for the current UTC
month, tenant-scoped: leads from ``leads``, runs from ``workflow_runs``,
messages from ``event_outbox`` rows whose kind marks a sent message
(``message.sent`` / ``whatsapp.sent``). Nothing is double-counted in a
separate ledger, so the numbers always match the tenant's real data.

The check runs before every run creation: a ``before_insert`` listener on
``WorkflowRun`` (registered when this package is imported, which
``app.main`` does while wiring the budgets router) raises
:class:`BudgetExceededError` when the tenant is already at a limit, so no
run row is written. The API layer turns that into a typed 402 and writes
the audit event (the insert transaction itself is rolled back, so the
audit cannot live inside it).
"""
import json
from datetime import datetime, timezone

from sqlalchemy import event, func, select
from sqlalchemy.orm import Session, object_session

from ..leads import Lead
from ..models import AuditEvent, EventOutbox, WorkflowRun, utcnow
from . import TenantBudget

RESOURCES = ("leads", "runs", "messages")
MESSAGE_KINDS = ("message.sent", "whatsapp.sent")


class BudgetExceededError(Exception):
    """Typed 402: the tenant is at a monthly budget limit."""

    status_code = 402
    code = "budget_exceeded"

    def __init__(self, tenant_id: int, resource: str, limit: int, used: int):
        super().__init__(
            "monthly %s budget exceeded for tenant %s: %s/%s"
            % (resource, tenant_id, used, limit))
        self.tenant_id = tenant_id
        self.resource = resource
        self.limit = limit
        self.used = used

    def detail(self) -> dict:
        return {"code": self.code, "resource": self.resource,
                "limit": self.limit, "used": self.used,
                "message": "Monthly %s limit reached (%s/%s). "
                           "Budget badhao ya agle mahine tak ruko."
                           % (self.resource, self.used, self.limit)}


def _month_start(now: datetime | None = None) -> datetime:
    now = now or utcnow()
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0,
                       tzinfo=timezone.utc)


def get_budget(db: Session, tenant_id: int) -> TenantBudget | None:
    return db.scalar(select(TenantBudget).where(TenantBudget.tenant_id == tenant_id))


def _count(db: Session, model, tenant_id: int, since: datetime, *extra) -> int:
    return db.scalar(select(func.count()).select_from(model).where(
        model.tenant_id == tenant_id, model.created_at >= since, *extra)) or 0


def usage(db: Session, tenant_id: int, now: datetime | None = None) -> dict:
    since = _month_start(now)
    return {
        "leads": _count(db, Lead, tenant_id, since),
        "runs": _count(db, WorkflowRun, tenant_id, since),
        "messages": _count(db, EventOutbox, tenant_id, since,
                           EventOutbox.kind.in_(MESSAGE_KINDS)),
    }


def limits_of(budget: TenantBudget | None) -> dict:
    if budget is None:
        return {resource: None for resource in RESOURCES}
    return {resource: getattr(budget, resource + "_limit") for resource in RESOURCES}


def set_limits(db: Session, tenant_id: int, limits: dict,
               actor: str = "system") -> TenantBudget:
    """Set (or clear, with None) the tenant's monthly limits. Caller commits."""
    for resource, value in limits.items():
        if resource not in RESOURCES:
            raise ValueError("unknown budget resource: %s" % resource)
        if value is not None and (not isinstance(value, int) or value < 0):
            raise ValueError("%s limit must be a non-negative integer or null" % resource)
    budget = get_budget(db, tenant_id)
    if budget is None:
        budget = TenantBudget(tenant_id=tenant_id)
        db.add(budget)
    for resource, value in limits.items():
        setattr(budget, resource + "_limit", value)
    budget.updated_at = utcnow()
    db.add(AuditEvent(tenant_id=tenant_id, actor=actor, action="budget.updated",
                      target="tenant:%s" % tenant_id,
                      meta=json.dumps({"limits": limits_of(budget)}, ensure_ascii=False)))
    db.flush()
    return budget


def check(db: Session, tenant_id: int, resource: str = "runs") -> None:
    """Raise BudgetExceededError if the tenant is at ``resource``'s limit."""
    budget = get_budget(db, tenant_id)
    if budget is None:
        return
    limit = getattr(budget, resource + "_limit")
    if limit is None:
        return
    used = usage(db, tenant_id)[resource]
    if used >= limit:
        raise BudgetExceededError(tenant_id, resource, limit, used)


def check_before_run(db: Session, tenant_id: int) -> None:
    """Spend check before a run: every limited resource must have headroom."""
    for resource in RESOURCES:
        check(db, tenant_id, resource)


def audit_exceeded(db: Session, error: BudgetExceededError, actor: str = "system") -> None:
    db.add(AuditEvent(tenant_id=error.tenant_id, actor=actor,
                      action="budget.exceeded", target="tenant:%s" % error.tenant_id,
                      meta=json.dumps(error.detail(), ensure_ascii=False)))
    db.commit()


@event.listens_for(WorkflowRun, "before_insert")
def _spend_check_before_run(mapper, connection, target) -> None:
    session = object_session(target)
    if session is None or target.tenant_id is None:
        return
    # autoflush off: the pending run itself is not counted yet, which is
    # exactly "check before the run is created".
    with session.no_autoflush:
        check_before_run(session, target.tenant_id)
