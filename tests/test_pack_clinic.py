"""Check the declarative clinic pack, not execution of its workflows or policies."""
import re
from string import Formatter

import pytest

from app import orchestrator
from app.packs import PackError, list_packs, load_pack, validate
from app.workflows import lead_response, missed_call


@pytest.fixture
def clinic():
    return load_pack("clinic")


def test_clinic_has_pack_spec_shape_and_loads_in_legacy_loader(clinic):
    assert clinic["key"] == "clinic"
    assert re.fullmatch(r"\d+\.\d+\.\d+", clinic["version"])
    assert clinic["label"] == clinic["name"]
    (role,) = clinic["roles"]
    assert all(role[field] for field in ("id", "name", "title", "station", "goal"))
    (department,) = clinic["departments"]
    (agent,) = department["agents"]
    assert (role["name"], role["title"], role["station"]) == (
        agent["name"], agent["role"], department["key"]
    )
    assert clinic["connectors"] == agent["tools"] == ["whatsapp"]
    assert {item["id"] for item in clinic["kpis"]} == {
        "clinic_appointment_workflows_completed", "clinic_pending_escalations"
    }
    assert all(item["label"] and item["formula"] for item in clinic["kpis"])


def test_clinic_requires_the_front_desk_department_in_legacy_loader(clinic):
    del clinic["departments"]
    with pytest.raises(PackError, match="missing required field: departments"):
        validate(clinic)


def test_clinic_stays_out_of_an_existing_pack_allowlist(monkeypatch):
    list_packs.cache_clear()
    try:
        monkeypatch.setenv("ENABLED_PACKS", "real_estate")
        assert "clinic" not in list_packs()
    finally:
        list_packs.cache_clear()


def test_clinic_declares_known_steps_and_gates_customer_contact_and_booking(clinic, monkeypatch):
    # Re-create startup registration on an isolated dictionary. Registration of a
    # step name in another workflow does not make a clinic workflow runnable.
    monkeypatch.setattr(orchestrator, "WORKFLOWS", dict(orchestrator.WORKFLOWS))
    lead_response.register()
    missed_call.register()
    known_steps = {step for steps in orchestrator.WORKFLOWS.values() for step in steps}
    expected_gates = {
        "clinic_appointment_booking": {"book", "send"},
        "clinic_follow_up": {"send"},
        "clinic_review_ask": {"send"},
        "clinic_human_escalation": set(),
    }
    workflows = clinic["workflows"]
    assert len(workflows) == len(expected_gates)
    assert {workflow["id"] for workflow in workflows} == expected_gates.keys()
    for workflow in workflows:
        steps = workflow["steps"]
        approvals = set(workflow["approval_steps"])
        assert workflow["name"] and steps
        assert set(steps) <= known_steps
        assert approvals <= set(steps)
        assert orchestrator.APPROVAL_STEPS.intersection(steps) <= approvals
        assert approvals == expected_gates[workflow["id"]]
        if "send" in steps:
            assert steps.index("draft") < steps.index("send")
        if "book" in steps:
            assert steps.index("book") < steps.index("draft")


def test_clinic_templates_render_without_patient_data_or_unfilled_slots(clinic):
    template_keys = {
        workflow["template"] for workflow in clinic["workflows"] if "send" in workflow["steps"]
    }
    assert template_keys == clinic["templates"].keys()
    for template in clinic["templates"].values():
        assert all(field is None for _, field, _, _ in Formatter().parse(template))
        assert template.format() and "{" not in template and "}" not in template


def test_clinic_declares_emergency_and_high_impact_human_handoff(clinic):
    compliance = clinic["compliance"]
    keywords = set(compliance["escalate_keywords"])
    assert {"legal", "court", "refund", "fraud", "police", "payment"} <= keywords
    assert "emergency" in compliance["emergency_keywords"]
    assert set(compliance["emergency_keywords"]) <= keywords
    assert "local emergency services" in compliance["emergency_staff_instruction"]
    assert any("medical advice" in claim for claim in compliance["forbidden_claims"])
    handoff = next(wf for wf in clinic["workflows"] if wf["id"] == compliance["escalation_workflow"])
    assert handoff["steps"] == ["validate", "notify_human"]
    assert not handoff["approval_steps"]
