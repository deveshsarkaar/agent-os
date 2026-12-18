"""Data-only contract for Search Visibility & AI Optimization."""
import re

import pytest

from app.models import EventOutbox
from app.packs import COMPLIANCE_KEYWORDS, PackError, load_pack, validate_pack
from app.taxonomy import INDUSTRIES

KEY = "search_visibility_agency"


def test_pack_matches_taxonomy_and_keeps_outbound_tools_disabled():
    pack = validate_pack(load_pack(KEY))
    entry = next(item for item in INDUSTRIES if item["slug"].replace("-", "_") == KEY)
    assert pack["key"] == KEY and pack["name"] == entry["name"]
    assert re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", pack["version"])
    departments = pack["departments"]
    assert 3 <= len(departments) <= 6
    assert [department["id"] for department in departments] == entry["departments"]
    assert all(department["id"] == department["key"] for department in departments)
    assert all(1 <= len(department["agents"]) <= 3 for department in departments)
    agents = [agent for department in departments for agent in department["agents"]]
    ids = [agent["id"] for agent in agents]
    assert len(ids) == len(set(ids)) and all(agent_id.startswith(f"{KEY}_") for agent_id in ids)
    assert all(agent["tools"] == [] for agent in agents)

    activities = {activity["slug"]: activity for activity in pack["activities"]}
    assert len(activities) == len(pack["activities"])
    for slug, _, departments, _ in entry["activities"]:
        assert activities[slug]["departments"] == departments
    covered = {department for activity in activities.values() for department in activity["departments"]}
    assert covered == set(entry["departments"])
    for activity in activities.values():
        assert all(activity[field].strip() for field in ("trigger", "first_message", "action", "escalation"))
        assert "{" not in activity["first_message"] and "}" not in activity["first_message"]
        assert activity["escalation"] in {"none", f"{KEY}_staff"}


def test_metrics_have_explicit_sources_and_are_unavailable_until_wired():
    pack = validate_pack(load_pack(KEY))
    expected = {"citation_observations_recorded": "citation_observation_recorded", "listing_corrections_confirmed": "listing_correction_confirmed"}
    assert {metric["key"] for metric in pack["kpis"]} == set(expected)
    assert 2 <= len(pack["kpis"]) <= 5
    table = EventOutbox.__table__
    assert {"tenant_id", "created_at", "kind", "payload"} <= set(table.c.keys())
    for metric in pack["kpis"]:
        source = metric["source"]
        event = f"{KEY}.{expected[metric['key']]}"
        assert source["table"] == table.name
        assert source["kind"] == event
        assert metric["formula"] == f"count({event.replace('.', '_')})"
        assert source["distinct_payload_field"] == "reference_id"
        assert source["scope"] == "Current tenant and event creation time within the reporting period."
        assert source["record_when"] and source["availability"].startswith("Unavailable")


def test_sensitive_requests_go_to_staff_before_activity():
    pack = validate_pack(load_pack(KEY))
    assert set(COMPLIANCE_KEYWORDS) <= set(pack["compliance_keywords"])
    policy = pack["policy"]
    assert policy["outbound_approval_required"] is True
    assert policy["escalation_before_activity"] is True
    assert policy["medical_answers_allowed"] is False
    assert policy["legal_answers_allowed"] is False
    rules = {rule["key"]: rule for rule in policy["escalation_rules"]}
    assert set(rules) == {"emergency", "legal_refund_or_fraud", "guarantees_or_account_changes"}
    assert rules["emergency"]["priority"] == "immediate"
    assert rules["guarantees_or_account_changes"]["priority"] == "human_review"
    assert all(rule["route"] == f"{KEY}_staff" and rule["expected_action"].strip() for rule in rules.values())
    assert any(activity["escalation"] == f"{KEY}_staff" for activity in pack["activities"])


def test_validator_rejects_duplicate_agent_ids():
    pack = load_pack(KEY)
    pack["departments"][1]["agents"][0]["id"] = pack["departments"][0]["agents"][0]["id"]
    with pytest.raises(PackError, match="duplicate role id"):
        validate_pack(pack)


def test_validator_rejects_invalid_formula_and_missing_compliance():
    pack = load_pack(KEY)
    pack["kpis"][0]["formula"] = "count(invalid; formula)"
    with pytest.raises(PackError, match="KPI formula not computable"):
        validate_pack(pack)
    pack = load_pack(KEY)
    pack["compliance_keywords"].remove("fraud")
    with pytest.raises(PackError, match="compliance keywords missing"):
        validate_pack(pack)
