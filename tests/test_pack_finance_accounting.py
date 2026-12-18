"""Data-only checks for the Finance & Accounting industry pack."""
import re

import pytest

from app.models import EventOutbox
from app.packs import COMPLIANCE_KEYWORDS, PackError, load_pack, validate_pack
from app.taxonomy import INDUSTRIES


KEY = 'finance_accounting'


def test_pack_loads_and_matches_taxonomy():
    pack = validate_pack(load_pack(KEY))
    industry = next(item for item in INDUSTRIES if item["slug"].replace("-", "_") == KEY)
    assert pack["key"] == KEY
    assert pack["name"] == industry["name"]
    assert re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", pack["version"])
    departments = pack["departments"]
    assert 3 <= len(departments) <= 6
    keys = {department["key"] for department in departments}
    assert keys == set(industry["departments"])
    assert len(keys) == len(departments)
    assert all(department["id"] == department["key"] for department in departments)
    assert all(1 <= len(department["agents"]) <= 3 for department in departments)
    roles = [agent["id"] for department in departments for agent in department["agents"]]
    assert len(roles) == len(set(roles)) and all(roles)
    activities = pack["activities"]
    activity_keys = {activity["slug"] for activity in activities}
    assert len(activity_keys) == len(activities)
    assert {item[0] for item in industry["activities"]} <= activity_keys
    assert {key for activity in activities for key in activity["departments"]} == keys
    for activity in activities:
        assert all(activity[field].strip() for field in ("trigger", "first_message", "action", "escalation"))
        assert not {"{", "}"}.intersection(activity["first_message"])


def test_kpis_name_scoped_event_sources():
    kpis = validate_pack(load_pack(KEY))["kpis"]
    table = EventOutbox.__table__
    assert {"tenant_id", "kind", "created_at", "payload"} <= set(table.c.keys())
    assert 2 <= len(kpis) <= 5
    assert len({kpi["key"] for kpi in kpis}) == len(kpis)
    for kpi in kpis:
        assert re.fullmatch(r"[a-z0-9_+\-*/() .]+", kpi["formula"])
        assert kpi["source"]["table"] == table.name
        assert kpi["source"]["kind"].startswith(f"{KEY}.")
        assert kpi["formula"] == f"count({kpi['source']['kind'].replace('.', '_')})"
        assert kpi["source"]["distinct_payload_field"] == "reference_id"
        assert kpi["source"]["availability"].startswith("Unavailable")


def test_pack_declares_human_handoff_before_routine_actions():
    pack = validate_pack(load_pack(KEY))
    assert set(COMPLIANCE_KEYWORDS) <= set(pack["compliance_keywords"])
    policy = pack["policy"]
    assert policy["outbound_approval_required"] is True
    assert policy["escalation_before_activity"] is True
    rules = {rule["key"]: rule for rule in policy["escalation_rules"]}
    assert {"emergency", "refund_or_dispute", 'financial_advice_or_filing'} <= rules.keys()
    assert rules["emergency"]["priority"] == "immediate"
    assert all(rule["route"].endswith("_staff") and rule["expected_action"] for rule in rules.values())
    assert policy["medical_answers_allowed"] is False
    assert policy["legal_answers_allowed"] is False
    assert {"price_approval_refund", "medical_or_legal_advice"} <= rules.keys()


def test_core_validator_rejects_duplicate_role_and_invalid_kpi():
    pack = load_pack(KEY)
    pack["departments"][1]["agents"][0]["id"] = pack["departments"][0]["agents"][0]["id"]
    with pytest.raises(PackError, match="duplicate role id"):
        validate_pack(pack)

    pack = load_pack(KEY)
    pack["kpis"][0]["formula"] = "count(invalid;formula)"
    with pytest.raises(PackError, match="KPI formula not computable"):
        validate_pack(pack)
