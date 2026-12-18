
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine,select
from sqlalchemy.orm import sessionmaker
from app.db import Base
from app import models
from app.approvals import service
def _db():
    e=create_engine("sqlite://")
    Base.metadata.create_all(e)
    db=sessionmaker(bind=e)()
    db.add_all([models.Tenant(id=1,slug="a",name="A"),models.Tenant(id=2,slug="b",name="B"),
      models.WorkflowRun(id=1,tenant_id=1,workflow_key="outreach",status="waiting",idempotency_key="k1"),
      models.WorkflowRun(id=2,tenant_id=1,workflow_key="outreach",status="waiting",idempotency_key="k2")])
    db.commit()
    return db
def test_approve_resumes_and_double_409():
    db=_db()
    i=service.request(db,1,1,"send",{"x":1},"u1")
    assert service.request(db,1,1,"send",{},"u1")==i
    assert service.decide(db,1,i,"approve","","boss")["run_status"]=="running"
    with pytest.raises(HTTPException) as e:
        service.decide(db,1,i,"approve","","boss")
    assert e.value.status_code==409
    assert db.scalar(select(models.AuditEvent)) is not None
def test_reject_closes_and_cross_tenant_404():
    db=_db()
    i=service.request(db,1,2,"send",{},"u1")
    with pytest.raises(HTTPException) as e:
        service.decide(db,2,i,"approve","","x")
    assert e.value.status_code==404
    assert service.decide(db,1,i,"reject","no","boss")["run_status"]=="closed"
