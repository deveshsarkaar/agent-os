
import json
import re
from datetime import datetime,timezone
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.db import Base
from app import models
from app.reports.daily import build,whatsapp_text
def _db():
    e=create_engine("sqlite://")
    Base.metadata.create_all(e)
    return sessionmaker(bind=e)()
def test_empty_day_nulls():
    r=build(_db(),1,"2026-12-17")
    assert r["leads"] is None and r["cost_per_lead"] is None
    assert not re.findall(r"\d+",whatsapp_text(r).split("\n",1)[1])
def test_one_lead_counts_move():
    db=_db()
    db.add(models.Tenant(id=1,slug="a",name="A"))
    db.add(models.WorkflowRun(tenant_id=1,workflow_key="lead",status="running",idempotency_key="k",payload=json.dumps({"first_reply_seconds":60,"visit_booked":True}),created_at=datetime(2026,12,17,10,tzinfo=timezone.utc)))
    db.commit()
    r=build(db,1,"2026-12-17")
    assert r["leads"]==1 and r["visits_booked"]==1 and r["median_first_reply_seconds"]==60
    assert "1" in whatsapp_text(r)
