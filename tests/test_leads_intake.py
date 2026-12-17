import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Barrier

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db import Base, get_db
from app.leads import router, routes
from app.models import EventOutbox, Membership, TaskRun, Tenant, User, WorkflowRun
from app.security import issue_token
from app.workflows.lead_response import STEPS


@pytest.fixture
def intake(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'intake.db'}")
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(engine)
    with sessions.begin() as db:
        tenants = [Tenant(slug=f"intake-test-{n}", name=f"Intake tenant {n}") for n in range(2)]
        users = [User(email=f"user{n}@example.invalid", password_hash="unused") for n in range(3)]
        db.add_all(tenants + users)
        db.flush()
        db.add_all([Membership(user_id=user.id, tenant_id=tenant.id)
                    for user, tenant in zip(users, tenants)])
    app = FastAPI()
    app.include_router(router)

    def test_db():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = test_db
    # Freeze the receipt day so CI crossing midnight can't change idempotency.
    monkeypatch.setattr(routes, "utcnow", lambda: datetime(2030, 1, 1, tzinfo=timezone.utc))
    headers = [{"Authorization": f"Bearer {issue_token(user.id)}"} for user in users]
    with TestClient(app) as client:
        yield client, sessions, headers, [tenant.id for tenant in tenants]
    engine.dispose()


@pytest.fixture
def lead():
    # NANP fictional range; no real contact data is needed to test formatting.
    return {
        "phone": f"+{1} ({202}) 555-{100:04d}",
        "source": "  Website  ",
        "message": " Ask for an appointment ",
        "consent": True,
    }


def test_intake_persists_the_lead_and_enqueues_each_step_once(intake, lead):
    client, sessions, headers, [tenant, _] = intake
    first = client.post("/api/leads", headers=headers[0], json=lead)
    assert first.status_code == 202
    run_id = first.json()["run_id"]
    replay = client.post("/api/leads", headers=headers[0], json={
        **lead, "phone": "".join(filter(str.isdigit, lead["phone"])),
        "source": "website", "message": "Do not overwrite the original",
    })
    assert replay.status_code == 202
    assert replay.json() == first.json()
    with sessions() as db:
        run = db.scalars(select(WorkflowRun)).one()
        assert (run.id, run.tenant_id, run.workflow_key) == (run_id, tenant, "lead_response")
        stored = json.loads(run.payload)["lead"]
        assert stored["message"] == lead["message"].strip()
        assert stored["source"] == "website"
        assert stored["phone"] == "+" + "".join(filter(str.isdigit, lead["phone"]))
        assert stored["consent"] is True
        tasks = db.scalars(select(TaskRun).order_by(TaskRun.id)).all()
        assert [task.step for task in tasks] == STEPS
        assert all(task.run_id == run_id and task.tenant_id == tenant for task in tasks)
        assert [task.status for task in tasks] == ["queued"] + ["blocked"] * (len(STEPS) - 1)
        assert db.scalars(select(EventOutbox)).one().kind == "run.started"


def test_same_lead_has_independent_runs_by_tenant_source_and_utc_day(intake, lead, monkeypatch):
    client, sessions, headers, tenants = intake
    first = client.post("/api/leads", headers=headers[0], json=lead)
    another_tenant = client.post("/api/leads", headers=headers[1], json=lead)
    another_source = client.post("/api/leads", headers=headers[0], json={**lead, "source": "portal"})
    monkeypatch.setattr(routes, "utcnow", lambda: datetime(2030, 1, 2, tzinfo=timezone.utc))
    tomorrow = client.post("/api/leads", headers=headers[0], json=lead)
    responses = [first, another_tenant, another_source, tomorrow]
    assert [response.status_code for response in responses] == [202] * 4
    assert len({response.json()["run_id"] for response in responses}) == 4
    with sessions() as db:
        runs = {run.id: run.tenant_id for run in db.scalars(select(WorkflowRun))}
        assert runs[another_tenant.json()["run_id"]] == tenants[1]
        assert runs[first.json()["run_id"]] == tenants[0]


def test_concurrent_replays_create_one_run(intake, lead):
    client, sessions, headers, _ = intake
    start = Barrier(2)

    def post():
        start.wait(timeout=5)
        return client.post("/api/leads", headers=headers[0], json=lead)

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: post(), range(2)))
    assert [response.status_code for response in responses] == [202, 202]
    assert responses[0].json() == responses[1].json()
    with sessions() as db:
        assert db.scalars(select(WorkflowRun)).one()


@pytest.mark.parametrize("invalid", [
    {"phone": "not a phone"},
    {"message": "  "},
    {"source": "  "},
    {"consent": False},
    {"consent": 1},
    {"tenant_id": 1},
])
def test_invalid_payload_creates_no_runs(intake, lead, invalid):
    client, sessions, headers, _ = intake
    response = client.post("/api/leads", headers=headers[0], json={**lead, **invalid})
    assert response.status_code == 422
    with sessions() as db:
        assert db.scalar(select(WorkflowRun)) is None


def test_missing_consent_is_rejected(intake, lead):
    client, _, headers, _ = intake
    del lead["consent"]
    assert client.post("/api/leads", headers=headers[0], json=lead).status_code == 422


def test_auth_and_tenant_membership_are_required(intake, lead):
    client, sessions, headers, tenants = intake
    assert client.post("/api/leads", json=lead).status_code == 401
    assert client.post("/api/leads", headers=headers[2], json=lead).status_code == 403
    wrong_tenant = {**headers[0], "X-Tenant-Id": str(tenants[1])}
    assert client.post("/api/leads", headers=wrong_tenant, json=lead).status_code == 403
    with sessions() as db:
        assert db.scalar(select(WorkflowRun)) is None


def test_explicit_tenant_header_selects_only_a_membership(intake, lead):
    client, sessions, headers, tenants = intake
    with sessions.begin() as db:
        member_id = db.scalar(select(Membership.user_id).where(Membership.tenant_id == tenants[0]))
        db.add(Membership(user_id=member_id, tenant_id=tenants[1]))
    response = client.post("/api/leads", headers={**headers[0], "X-Tenant-Id": str(tenants[1])}, json=lead)
    assert response.status_code == 202
    with sessions() as db:
        assert db.scalars(select(WorkflowRun)).one().tenant_id == tenants[1]
