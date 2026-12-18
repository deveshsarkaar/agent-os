import json

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from app.db import Base
from app.leads import Lead
from app.leads.status import ALLOWED, STATUSES, can_move, is_valid, set_status
from app.migrations.lead_status import apply
from app.models import AuditEvent, EventOutbox, Tenant


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(
        bind=engine,
        tables=[Tenant.__table__, Lead.__table__, AuditEvent.__table__,
                EventOutbox.__table__])
    with Session(engine) as session:
        session.add_all([Tenant(id=1, slug="one", name="One"),
                         Tenant(id=2, slug="two", name="Two")])
        session.commit()
        yield session


def make_lead(db, tenant_id=1, status=None):
    lead = Lead(tenant_id=tenant_id, name="Riya", phone="9000000501",
                source="portal")
    if status is not None:
        lead.status = status
    db.add(lead)
    db.commit()
    return lead


def test_default_status_new(db):
    lead = make_lead(db)
    assert lead.status == "new"
    assert lead.status_changed_at is None
    column = Lead.__table__.c.status
    assert column.nullable is False
    assert str(column.server_default.arg) == "new"


def test_statuses_and_transitions():
    assert STATUSES == ("new", "contacted", "qualified", "visit_booked",
                        "negotiation", "won", "lost")
    assert ALLOWED["new"] == {"contacted", "lost"}
    assert ALLOWED["contacted"] == {"qualified", "lost"}
    assert ALLOWED["qualified"] == {"visit_booked", "negotiation", "lost"}
    assert ALLOWED["visit_booked"] == {"negotiation", "won", "lost"}
    assert ALLOWED["negotiation"] == {"won", "lost"}
    assert ALLOWED["won"] == set()
    assert ALLOWED["lost"] == set()
    assert is_valid("won") and not is_valid("closed")
    assert can_move("new", "contacted")
    assert not can_move("new", "won")
    assert not can_move("won", "lost")
    assert not can_move("bogus", "lost")


def test_set_status_writes_one_event(db):
    lead = make_lead(db)
    assert set_status(db, lead, "contacted", note="call kiya") is True
    db.commit()
    assert lead.status == "contacted"
    assert lead.status_changed_at is not None
    events = db.scalars(select(AuditEvent)).all()
    assert len(events) == 1
    assert events[0].tenant_id == 1
    assert events[0].action == "lead_status"
    meta = json.loads(events[0].meta)
    assert meta["kind"] == "lead_status"
    assert meta["payload"] == {"from": "new", "to": "contacted",
                               "note": "call kiya"}
    outbox = db.scalars(select(EventOutbox)).all()
    assert len(outbox) == 1
    assert outbox[0].kind == "lead_status"
    assert json.loads(outbox[0].payload)["to"] == "contacted"


def test_set_status_same_target_false_no_event(db):
    lead = make_lead(db)
    assert set_status(db, lead, "new") is False
    assert db.scalar(select(func.count()).select_from(AuditEvent)) == 0


def test_invalid_move_raises_and_row_unchanged(db):
    lead = make_lead(db)
    with pytest.raises(ValueError):
        set_status(db, lead, "won")
    with pytest.raises(ValueError):
        set_status(db, lead, "bogus")
    db.rollback()
    db.refresh(lead)
    assert lead.status == "new"
    assert lead.status_changed_at is None
    assert db.scalar(select(func.count()).select_from(AuditEvent)) == 0


def test_cross_tenant_safe(db):
    lead = make_lead(db, tenant_id=2)
    db.info["tenant_id"] = 1
    with pytest.raises(ValueError):
        set_status(db, lead, "contacted")
    db.rollback()
    db.refresh(lead)
    assert lead.status == "new"
    assert db.scalar(select(func.count()).select_from(AuditEvent)) == 0


def test_migration_idempotent():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE leads (id INTEGER PRIMARY KEY, "
            "tenant_id INTEGER, name VARCHAR(200))"))
        conn.execute(text(
            "INSERT INTO leads (id, tenant_id, name) VALUES (1, 1, 'Old')"))
    assert apply(engine) == ["status", "status_changed_at"]
    assert apply(engine) == []
    with engine.connect() as conn:
        columns = {row[1] for row in
                   conn.execute(text("PRAGMA table_info(leads)"))}
        assert {"status", "status_changed_at"} <= columns
        row = conn.execute(text(
            "SELECT status, status_changed_at FROM leads WHERE id=1")).one()
        assert row[0] == "new"
        assert row[1] is None
