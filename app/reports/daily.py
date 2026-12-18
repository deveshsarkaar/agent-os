
"""Daily report counted from stored rows; missing data is null."""
import json
import statistics
from datetime import date,datetime,time,timedelta,timezone
from sqlalchemy import select
from ..models import Approval,UsageRecord,WorkflowRun
def build(db,tenant_id,day):
    if isinstance(day,str):
        day=date.fromisoformat(day)
    start=datetime.combine(day,time.min,tzinfo=timezone.utc)
    end=start+timedelta(days=1)
    runs=db.scalars(select(WorkflowRun).where(WorkflowRun.tenant_id==tenant_id,WorkflowRun.created_at>=start,WorkflowRun.created_at<end)).all()
    if not runs:
        return {"day":str(day),"leads":None,"median_first_reply_seconds":None,"visits_booked":None,"approvals_waiting":None,"cost_per_lead":None}
    replies=[]
    visits=0
    for r in runs:
        try:
            p=json.loads(r.payload or "{}")
        except Exception:
            p={}
        if isinstance(p.get("first_reply_seconds"),(int,float)):
            replies.append(p["first_reply_seconds"])
        if p.get("visit_booked") or "visit" in str(p.get("outcome","")).lower():
            visits+=1
    waiting=len(db.scalars(select(Approval).where(Approval.tenant_id==tenant_id,Approval.status=="pending",Approval.created_at<end)).all())
    usage=db.scalars(select(UsageRecord).where(UsageRecord.tenant_id==tenant_id,UsageRecord.created_at>=start,UsageRecord.created_at<end)).all()
    cost=(sum(u.cost_micros for u in usage)/1_000_000/len(runs)) if usage else None
    return {"day":str(day),"leads":len(runs),"median_first_reply_seconds":statistics.median(replies) if replies else None,"visits_booked":visits,"approvals_waiting":waiting,"cost_per_lead":cost}
def whatsapp_text(report):
    labels=[("leads","Aaj ke leads"),("median_first_reply_seconds","Pehla reply (median seconds)"),("visits_booked","Visits booked"),("approvals_waiting","Approval waiting"),("cost_per_lead","Cost per lead")]
    lines=["Daily Report "+str(report.get("day",""))]
    for k,label in labels:
        v=report.get(k)
        if v is not None:
            lines.append(f"{label}: {v}")
    if len(lines)==1:
        lines.append("Aaj ka data abhi nahi hai.")
    return "\n".join(lines)[:4000]
