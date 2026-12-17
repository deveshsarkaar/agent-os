from string import Formatter

import pytest

from app.orchestrator import APPROVAL_STEPS, WORKFLOWS
from app.packs import PackError, list_packs, load_pack, validate
from app.workflows import lead_response, missed_call  # noqa: F401 (register platform steps)

WORKFLOW_APPROVALS = {
    "enquiry_reply": {"send"},
    "test_drive_booking": {"book", "send"},
    "finance_handoff": {"notify_human"},
    "service_reminder": {"send"},
}


def test_car_dealer_loads_with_matching_roles_and_departments():
    pack = load_pack("car_dealer")
    assert pack["key"] == "car_dealer"
    assert pack["label"] == pack["name"] == "Car Dealership"
    assert pack["version"] == "1.0.0"
    assert pack["connectors"] == ["whatsapp"]
    agents = {
        (department["key"], agent["name"], agent["role"])
        for department in pack["departments"]
        for agent in department["agents"]
    }
    roles = pack["roles"]
    assert len({role["id"] for role in roles}) == len(roles) == 4
    assert {(role["station"], role["name"], role["title"]) for role in roles} == agents
    assert all(role["goal"].strip() for role in roles)
    assert {kpi["id"] for kpi in pack["kpis"]} == {"completed_workflows", "pending_approvals"}
    assert all(kpi["label"].strip() and "current tenant" in kpi["formula"] for kpi in pack["kpis"])


def test_car_dealer_uses_registered_step_names_and_declares_human_approval():
    registered_steps = {step for sequence in WORKFLOWS.values() for step in sequence}
    workflows = load_pack("car_dealer")["workflows"]
    assert {workflow["id"] for workflow in workflows} == WORKFLOW_APPROVALS.keys()
    assert len(workflows) == len(WORKFLOW_APPROVALS)
    for workflow in workflows:
        assert workflow["key"] == workflow["id"]
        assert workflow["name"].strip()
        steps = workflow["steps"]
        approvals = set(workflow["approval_steps"])
        assert steps[0] == "validate"
        assert len(steps) == len(set(steps))
        assert set(steps) <= registered_steps
        assert approvals == WORKFLOW_APPROVALS[workflow["id"]]
        assert approvals <= set(steps)
        if "send" in steps:
            assert "send" in approvals & APPROVAL_STEPS
            assert steps.index("draft") < steps.index("send")
        if workflow["id"] == "test_drive_booking":
            assert steps.index("book") < steps.index("draft")


def test_car_dealer_templates_are_self_contained_and_compliance_escalates():
    pack = load_pack("car_dealer")
    assert set(pack["templates"]) == WORKFLOW_APPROVALS.keys()
    for template in pack["templates"].values():
        assert template.strip()
        assert all(field is None for _, field, _, _ in Formatter().parse(template))
        assert template.format() == template
    compliance = pack["compliance"]
    assert {"on-road price", "loan approval"} <= set(compliance["forbidden_claims"])
    assert {"legal", "court", "payment", "refund", "fraud", "police", "loan", "on-road price"} <= set(
        compliance["escalate_keywords"]
    )
    assert "before assigning" in pack["templates"]["finance_handoff"]


def test_car_dealer_obeys_enabled_packs(monkeypatch):
    try:
        monkeypatch.setenv("ENABLED_PACKS", "real_estate")
        list_packs.cache_clear()
        assert "car_dealer" not in list_packs()
        monkeypatch.setenv("ENABLED_PACKS", "real_estate,car_dealer")
        list_packs.cache_clear()
        assert "car_dealer" in list_packs()
    finally:
        list_packs.cache_clear()


def test_pack_loader_rejects_car_dealer_with_no_departments():
    pack = load_pack("car_dealer")
    pack["departments"] = []
    with pytest.raises(PackError, match="missing required field: departments"):
        validate(pack)
