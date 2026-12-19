"""Insert inert sample data for the configured demo tenant once."""
from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import settings
from ..leads import Lead
from ..models import Agent, Approval, TaskRun, Tenant, WorkflowRun
from ..packs import default_pack, load_pack

_RUN_KEY = "demo-seed:current-pack:v1"
_SAMPLE_LEADS = (
    ("Aarav Shah", "Andheri West", "0000000001"),
    ("Ananya Rao", "Thane West", "0000000002"),
    ("Ishaan Mehta", "Vashi", "0000000003"),
)


def _empty_counts() -> dict[str, int]:
    return {"agents": 0, "leads": 0, "approvals": 0, "runs": 0}


def _demo_run_id(db: Session, tenant_id: int) -> int | None:
    return db.scalar(select(WorkflowRun.id).where(
        WorkflowRun.tenant_id == tenant_id, WorkflowRun.idempotency_key == _RUN_KEY))


def seed_demo_tenant(db: Session, tenant_id: int) -> dict[str, int]:
    """Seed only the configured, empty demo tenant. The caller owns the commit."""
    counts = _empty_counts()
    if not settings.demo_mode:
        return counts
    tenant = db.scalar(select(Tenant).where(
        Tenant.id == tenant_id, Tenant.slug == settings.demo_tenant_slug))
    if tenant is None:
        return counts
    db.flush()
    for model in (Agent, Lead, Approval, WorkflowRun, TaskRun):
        if db.scalar(select(model.id).where(model.tenant_id == tenant_id).limit(1)) is not None:
            return counts

    pack = load_pack(tenant.pack_key or default_pack())
    specs = []
    seen = set()
    for department in pack["departments"]:
        for agent in department["agents"]:
            identity = (department["key"], agent["name"], agent["role"])
            if identity not in seen:
                seen.add(identity)
                specs.append((department["key"], agent))
            if len(specs) == 2:
                break
        if len(specs) == 2:
            break
    if len(specs) != 2:
        raise ValueError(f"demo pack {pack['key']} needs two distinct agent roles")

    name, locality, _ = _SAMPLE_LEADS[0]
    run = WorkflowRun(
        tenant_id=tenant_id,
        workflow_key="demo_seed",
        idempotency_key=_RUN_KEY,
        status="running",
        payload=json.dumps({"demo": True, "pack": pack["key"],
                            "lead": {"name": name, "locality": locality}}, ensure_ascii=False),
    )
    connection = db.connection()
    if connection.dialect.name == "sqlite":
        driver = connection.connection.driver_connection
        if not driver.in_transaction:
            # sqlite3's legacy transaction mode does not begin a real
            # transaction for reads or SAVEPOINT. Keep the caller's rollback
            # in charge of the complete seed, including the marker run.
            connection.exec_driver_sql("BEGIN")
    try:
        with db.begin_nested():
            db.add(run)
            db.flush()
    except IntegrityError:
        # The run's tenant-scoped natural key owns the seed. Only a verified
        # duplicate is harmless; unrelated constraint errors remain visible.
        if _demo_run_id(db, tenant_id) is not None:
            return counts
        raise

    for department, agent in specs:
        db.add(Agent(tenant_id=tenant_id, department=department, name=agent["name"],
                     role=agent["role"], skills=", ".join(agent.get("skills", []))))
    for name, locality, phone in _SAMPLE_LEADS:
        db.add(Lead(tenant_id=tenant_id, name=name, phone=phone,
                    source=f"demo-seed:{pack['key']}",
                    message=f"Sample enquiry from {locality}, Mumbai MMR. Not a real customer."))
    # No executable TaskRun is attached. Deciding this illustrative approval
    # cannot queue a connector send, workflow step or any other external action.
    db.add(Approval(tenant_id=tenant_id, run_id=run.id, status="pending",
                    reason=f"Demo only: review the sample {pack['name']} enquiry."))
    db.flush()
    return {"agents": 2, "leads": 3, "approvals": 1, "runs": 1}


def seed_demo(db: Session) -> dict[str, int]:
    """Existing startup adapter; tenant and login provisioning are owned by startup."""
    if not settings.demo_mode:
        return _empty_counts()
    tenant_id = db.scalar(select(Tenant.id).where(Tenant.slug == settings.demo_tenant_slug))
    if tenant_id is None:
        return _empty_counts()
    counts = seed_demo_tenant(db, tenant_id)
    db.commit()
    return counts
