"""Config-only contract checks for Agriculture & AgriTech."""
import re

import pytest

from app.models import EventOutbox
from app.packs import COMPLIANCE_KEYWORDS, PackError, load_pack, validate_pack
from app.taxonomy import INDUSTRIES

KEY = "agriculture"


def test_pack_matches_taxonomy_and_activity_contract():
    pack = validate_pack(load_pack(KEY))
    industry = next(entry for entry in INDUSTRIES if entry["slug"].replace("-", "_") == KEY)
    assert pack["key"] == KEY and pack["name"] == industry["name"]
    assert re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", pack["version"])
    departments = pack["departments"]
    department_keys = {department["key"] for department in departments}
    assert 3 <= len(departments) <= 6
    assert len(department_keys) == len(departments)
    assert department_keys == set(industry["departments"])
    assert all(department["id"] == department["key"] for department in departments)
    assert all(1 <= len(department["agents"]) <= 3 for department in departments)
    role_ids = [agent["id"] for department in departments for agent in department["agents"]]
    assert all(role_ids) and len(role_ids) == len(set(role_ids))

    activities = {activity["slug"]: activity for activity in pack["activities"]}
    assert len(activities) == len(pack["activities"])
    for slug, _, expected_departments, _ in industry["activities"]:
        assert activities[slug]["departments"] == expected_departments
    assert {dept for activity in activities.values() for dept in activity["departments"]} == department_keys
    for activity in activities.values():
        for field in ("trigger", "first_message", "action", "escalation"):
            assert activity[field].strip()
        assert "{" not in activity["first_message"] and "}" not in activity["first_message"]


def test_kpis_reference_tenant_scoped_distinct_events():
    metrics = validate_pack(load_pack(KEY))["kpis"]
    assert len(metrics) == 2
    assert {metric["key"] for metric in metrics} == {"advisory_messages_sent", "input_shipments_confirmed"}
    table = EventOutbox.__table__
    assert {"tenant_id", "created_at", "kind", "payload"} <= set(table.c.keys())
    assert len({metric["source"]["kind"] for metric in metrics}) == len(metrics)
    for metric in metrics:
        source = metric["source"]
        assert source["table"] == table.name and source["kind"].startswith(f"{KEY}.")
        assert metric["formula"] == f"count({source['kind'].replace('.', '_')})"
        assert re.fullmatch(r"[a-z0-9_+\-*/() .]+", metric["formula"])
        assert source["distinct_payload_field"] == "reference_id"
        assert "tenant" in source["scope"] and "reporting period" in source["scope"]
        assert source["record_when"] and source["availability"].startswith("Unavailable")


def test_compliance_routes_sensitive_requests_to_staff():
    pack = validate_pack(load_pack(KEY))
    assert set(COMPLIANCE_KEYWORDS) <= set(pack["compliance_keywords"])
    policy = pack["policy"]
    assert policy["outbound_approval_required"] is True
    assert policy["escalation_before_activity"] is True
    assert policy["medical_answers_allowed"] is False
    assert policy["legal_answers_allowed"] is False
    staff_route = f"{KEY}_staff"
    rules = {rule["key"]: rule for rule in policy["escalation_rules"]}
    expected = {
        "emergency": "immediate", "price_approval_refund": "human_review",
        "medical_or_legal_advice": "human_review", "refund_or_dispute": "human_review",
        "agronomy_or_exposure": "human_review",
    }
    assert set(rules) == set(expected)
    for key, priority in expected.items():
        assert rules[key]["route"] == staff_route and rules[key]["priority"] == priority
        assert rules[key]["condition"] and rules[key]["expected_action"]
    handoff = next(activity for activity in pack["activities"] if activity["slug"] == "input-safety-handoff")
    assert handoff["escalation"] == staff_route


def test_validator_rejects_duplicate_role_and_invalid_formula():
    pack = load_pack(KEY)
    pack["departments"][1]["agents"][0]["id"] = pack["departments"][0]["agents"][0]["id"]
    with pytest.raises(PackError, match="duplicate role id"):
        validate_pack(pack)
    pack = load_pack(KEY)
    pack["kpis"][0]["formula"] = "count(invalid;formula)"
    with pytest.raises(PackError, match="KPI formula not computable"):
        validate_pack(pack)
