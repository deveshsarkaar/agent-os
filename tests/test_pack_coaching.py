from string import Formatter

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app import orchestrator
from app.models import Base, TaskRun, Tenant, WorkflowRun
from app.onboarding import OnboardingRequest, preview
from app.packs import list_packs, load_pack
from app.workflows import lead_response, missed_call


@pytest.fixture
def pack():
    return load_pack("coaching")


@pytest.fixture
def enabled_packs(monkeypatch):
    def set_enabled(value):
        monkeypatch.setenv("ENABLED_PACKS", value)
        list_packs.cache_clear()

    yield set_enabled
    list_packs.cache_clear()


def test_coaching_schema_and_onboarding(pack, enabled_packs):
    enabled_packs("real_estate,coaching")
    request = OnboardingRequest(industry="coaching", organization_name="Sample Academy")
    result = preview(request)
    role, = pack["roles"]
    department, = pack["departments"]
    agent, = department["agents"]

    assert result.industry == pack["key"] == "coaching"
    assert (result.departments, result.agents) == (1, 1)
    assert pack["version"] == "1.0.0"
    assert pack["label"] == pack["name"]
    assert role["id"] == "counsellor"
    assert role["title"] == agent["role"] == "Counsellor"
    assert role["name"] == agent["name"]
    assert role["station"] == department["key"]
    assert role["goal"]
    assert set(pack["connectors"]) == {"whatsapp"}


def test_coaching_cannot_be_selected_when_not_enabled(enabled_packs):
    enabled_packs("real_estate")
    with pytest.raises(ValidationError, match="unknown industry pack: coaching"):
        OnboardingRequest(industry="coaching", organization_name="Sample Academy")


def test_coaching_uses_registered_steps_and_declares_approval_for_effects(pack, monkeypatch):
    # Use the real startup registration functions without changing shared test state.
    registry = dict(orchestrator.WORKFLOWS)
    monkeypatch.setattr(orchestrator, "WORKFLOWS", registry)
    lead_response.register()
    missed_call.register()
    registered_steps = {step for steps in registry.values() for step in steps}
    workflows = {workflow["id"]: workflow for workflow in pack["workflows"]}
    assert len(workflows) == len(pack["workflows"]) == 3
    assert set(workflows) == {"demo_class_booking", "fee_follow_up", "parent_updates"}
    assert "send" in orchestrator.APPROVAL_STEPS

    for key, workflow in workflows.items():
        steps = workflow["steps"]
        approvals = set(workflow["approval_steps"])
        assert key == workflow["key"]
        assert workflow["name"]
        assert len(steps) == len(set(steps))
        assert set(steps) <= registered_steps
        assert steps[0] == "validate"
        assert steps[-2:] == ["draft", "send"]
        assert approvals == ({"book", "send"} if key == "demo_class_booking" else {"send"})
        assert approvals <= set(steps)
    assert workflows["demo_class_booking"]["steps"][1:3] == ["qualify", "book"]


def test_coaching_templates_do_not_require_unavailable_fields(pack):
    # Static messages are intentional: the shared runtime supplies no verified pack slots.
    assert set(pack["templates"]) == {workflow["id"] for workflow in pack["workflows"]}
    for template in pack["templates"].values():
        assert all(slot is None for _, slot, _, _ in Formatter().parse(template))
        assert template.format() == template
    assert "contact the office" in pack["templates"]["parent_updates"]


def test_coaching_policy_requires_review_for_discount_and_admission(pack):
    compliance = pack["compliance"]
    assert {"legal", "court", "payment", "refund", "fraud", "police", "discount", "admission"} <= set(
        compliance["escalate_keywords"]
    )
    claims = [claim.lower() for claim in compliance["forbidden_claims"]]
    for topic in ("fee discount", "admission"):
        assert any(topic in claim and "without explicit human approval" in claim for claim in claims)


def count_kpi(db, formula, tenant_id):
    # Prove the declarative counts can be implemented against today's persisted schema.
    # This is a test adapter, not a claim that the dashboard consumes pack KPIs.
    assert formula["aggregate"] == "count"
    assert formula["scope"] == "tenant_id"
    runs = WorkflowRun.__table__
    scope = (runs.c.tenant_id == tenant_id, runs.c.workflow_key == formula["workflow_key"])
    if formula["source"] == runs.name:
        return db.scalar(select(func.count()).select_from(runs).where(*scope))
    tasks = TaskRun.__table__
    assert formula["source"] == tasks.name
    joined = tasks.join(runs, (tasks.c.run_id == runs.c.id) & (tasks.c.tenant_id == runs.c.tenant_id))
    return db.scalar(select(func.count()).select_from(joined).where(
        *scope, tasks.c.step == formula["step"], tasks.c.status == formula["status"]
    ))


def test_coaching_kpis_count_matching_rows_for_one_tenant(pack):
    engine = create_engine("sqlite://")
    try:
        Base.metadata.create_all(engine, tables=[Tenant.__table__, WorkflowRun.__table__, TaskRun.__table__])
        with Session(engine) as db:
            for tenant_id in (1, 2):
                db.add(Tenant(id=tenant_id, slug=f"tenant-{tenant_id}", name="Sample Academy"))
                for offset, workflow_key in enumerate(("demo_class_booking", "fee_follow_up", "parent_updates")):
                    run_id = tenant_id * 10 + offset
                    db.add(WorkflowRun(id=run_id, tenant_id=tenant_id, workflow_key=workflow_key,
                                       idempotency_key=f"run-{run_id}"))
                    for step, status in (("draft", "queued"), ("send", "completed")):
                        db.add(TaskRun(run_id=run_id, tenant_id=tenant_id, step=step, status=status,
                                       idempotency_key=f"{run_id}-{step}"))
            db.add_all([
                TaskRun(run_id=11, tenant_id=1, step="draft", status="completed", idempotency_key="fee-draft"),
                TaskRun(run_id=12, tenant_id=1, step="send", status="waiting_approval", idempotency_key="parent-send"),
                TaskRun(run_id=21, tenant_id=2, step="draft", status="completed", idempotency_key="other-fee-draft"),
                TaskRun(run_id=22, tenant_id=2, step="send", status="waiting_approval", idempotency_key="other-send"),
            ])
            db.flush()
            assert {kpi["id"]: count_kpi(db, kpi["formula"], 1) for kpi in pack["kpis"]} == {
                "demo_requests": 1, "fee_follow_up_drafts": 1, "pending_parent_update_approvals": 1,
            }
            assert all(count_kpi(db, kpi["formula"], 3) == 0 for kpi in pack["kpis"])
    finally:
        engine.dispose()
