
"""Approval service: one pending per run/step, audit on decide."""
import json
from fastapi import HTTPException
from sqlalchemy import select
from ..models import Approval, AuditEvent, WorkflowRun, utcnow
# step/payload/requested_by encoded in reason JSON (no schema change allowed)
def _meta(a):
    try:
        return json.loads(a.reason or "{}")
    except Exception:
        return {}
def request(db,tenant_id,run_id,step,payload,requested_by):
    run=db.scalar(select(WorkflowRun).where(WorkflowRun.id==run_id,WorkflowRun.tenant_id==tenant_id))
    if run is None:
        raise HTTPException(404,"not found")
    for a in db.scalars(select(Approval).where(Approval.tenant_id==tenant_id,Approval.run_id==run_id,Approval.status=="pending")).all():
        if _meta(a).get("step")==step:
            return a.id
    a=Approval(tenant_id=tenant_id,run_id=run_id,status="pending",reason=json.dumps({"step":step,"payload":payload,"requested_by":requested_by}))
    db.add(a)
    db.commit()
    db.refresh(a)
    return a.id
def decide(db,tenant_id,approval_id,decision,note,decided_by):
    a=db.scalar(select(Approval).where(Approval.id==approval_id,Approval.tenant_id==tenant_id))
    if a is None:
        raise HTTPException(404,"not found")
    if a.status!="pending":
        raise HTTPException(409,"already decided")
    if decision not in ("approve","approved","reject","rejected"):
        raise HTTPException(400,"bad decision")
    approved=decision.startswith("approve")
    a.status="approved" if approved else "rejected"
    a.decided_by=str(decided_by)
    a.decided_at=utcnow()
    run=db.get(WorkflowRun,a.run_id)
    if run:
        run.status="running" if approved else "closed"
        if not approved:
            run.payload=json.dumps({**json.loads(run.payload or "{}"),"close_reason":note})
    db.add(AuditEvent(tenant_id=tenant_id,actor=str(decided_by),action="approval."+a.status,target=str(a.id),meta=json.dumps({"note":note})))
    db.commit()
    return {"id":a.id,"status":a.status,"run_status":run.status if run else None}
def list_approvals(db,tenant_id,status=None):
    q=select(Approval).where(Approval.tenant_id==tenant_id)
    if status:
        q=q.where(Approval.status==status)
    return [{"id":a.id,"run_id":a.run_id,"status":a.status,**_meta(a)} for a in db.scalars(q).all()]
