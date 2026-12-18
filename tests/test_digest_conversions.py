from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.leads import Lead
from app.models import Approval, Tenant, WorkflowRun
from app.reports.digest import build_digest


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(
        bind=engine,
        tables=[Tenant.__table__, Lead.__table__, Approval.__table__,
                WorkflowRun.__table__])
    with Session(engine) as session:
        session.add_all([Tenant(id=1, slug="one", name="One"),
                         Tenant(id=2, slug="two", name="Two")])
        session.commit()
        yield session


def add_lead(db, tenant_id, status, changed_at, phone):
    db.add(Lead(tenant_id=tenant_id, name="Lead", phone=phone,
                source="portal", status=status,
                status_changed_at=changed_at))


def test_digest_conversions_zero_then_one(db):
    now = datetime.now(timezone.utc)
    body = build_digest(db, 1)
    assert body["conversions_today"] == 0
    assert body["conversions_note"] == ""
    assert "0 conversions" in body["text"]

    add_lead(db, 1, "won", now, "9000000601")
    db.commit()
    body = build_digest(db, 1)
    assert body["conversions_today"] == 1
    assert body["conversions_note"] == ""
    assert "1 conversions" in body["text"]


def test_digest_yesterday_won_and_other_tenant_not_counted(db):
    now = datetime.now(timezone.utc)
    add_lead(db, 1, "won", now - timedelta(days=1), "9000000602")
    add_lead(db, 2, "won", now, "9000000603")
    add_lead(db, 1, "negotiation", now, "9000000604")
    db.commit()
    body = build_digest(db, 1)
    assert body["conversions_today"] == 0
    assert "0 conversions" in body["text"]
    assert build_digest(db, 2)["conversions_today"] == 1
