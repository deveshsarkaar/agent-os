"""M-PROD-14: common Indian agent names + pronunciation tolerance."""
import uuid

import pytest
from sqlalchemy import select

from app.config import settings
from app.db import SessionLocal
from app.demo import industries as demo_industries
from app.demo.industries import ensure_pack_demo
from app.models import Agent, Tenant
from app.packs import load_pack
from app.packs.roster_sync import REAL_ESTATE_RENAMES
from app.tenants.service import seed_pack_agents
from app.voice.named import (AgentResolutionError, build_instructions,
                             resolve_agent, resolve_agent_detailed)
from app.voice.profiles import FEMALE_NAMES, MALE_NAMES

EXPECTED = {
    "leads": ["Neha", "Amit", "Mohit", "Priya", "Sana"],
    "calling": ["Pooja", "Ram", "Riya", "Ravi", "Raj"],
    "followup": ["Isha", "Rohan", "Kavya", "Rahul", "Meera"],
    "crm": ["Arjun", "Anjali", "Nitin", "Nisha", "Suresh"],
    "outreach": ["Divya", "Karan", "Tina", "Manoj", "Rekha"],
    "content": ["Deepak", "Shilpa", "Sunil", "Ritu", "Ajay"],
}


def test_real_estate_roster_common_names():
    pack = load_pack("real_estate")
    names = []
    for dept in pack["departments"]:
        got = [a["name"] for a in dept["agents"]]
        assert got == EXPECTED[dept["key"]]
        names += got
        for spec in dept["agents"]:
            pool = FEMALE_NAMES if spec["gender"] == "female" else MALE_NAMES
            assert spec["name"].lower() in pool
    assert len(names) == 30 and len(set(names)) == 30


def _old_roster_tenant(db, slug):
    tenant = Tenant(slug=slug, name="Old Co", pack_key="real_estate")
    db.add(tenant)
    db.flush()
    ids = {}
    for dept, old, role, _new, gender in REAL_ESTATE_RENAMES:
        row = Agent(tenant_id=tenant.id, name=old, department=dept,
                    role=role, skills="seeded", gender=gender, voice="")
        db.add(row)
        db.flush()
        ids[(dept, old, role)] = row.id
    # User-created lookalike: same old name, different role/department.
    custom = Agent(tenant_id=tenant.id, name="Nia", department="leads",
                   role="Founder's assistant", skills="", gender="female",
                   voice="")
    db.add(custom)
    db.commit()
    return tenant, ids, custom.id


def _assert_renamed(db, tenant, ids, custom_id):
    rows = list(db.scalars(select(Agent).where(
        Agent.tenant_id == tenant.id)))
    roster = [r for r in rows if r.id != custom_id]
    assert len(roster) == 30  # renamed in place, no duplicates added
    for dept, old, role, new, gender in REAL_ESTATE_RENAMES:
        row = next(r for r in roster if r.id == ids[(dept, old, role)])
        assert row.department == dept and row.role == role
        assert row.name == new  # same row, renamed in place
        assert row.gender == gender and row.voice
    assert db.get(Agent, custom_id).name == "Nia"  # untouched


def test_seed_pack_agents_renames_old_roster_idempotently(client):
    pack = load_pack("real_estate")
    with SessionLocal() as db:
        tenant, ids, custom_id = _old_roster_tenant(
            db, "old-%s" % uuid.uuid4().hex[:8])
        assert seed_pack_agents(db, tenant, pack) == 0  # all slots exist
        db.commit()
        _assert_renamed(db, tenant, ids, custom_id)
        # Re-run (repeat activation): still no duplicates.
        assert seed_pack_agents(db, tenant, pack) == 0
        db.commit()
        _assert_renamed(db, tenant, ids, custom_id)


def test_ensure_pack_demo_renames_old_roster(client, monkeypatch):
    # Demo seed rows (leads/approval) are not under test here and their
    # idempotency keys are global to the one real demo tenant.
    monkeypatch.setattr(demo_industries, "seed_demo_pack",
                        lambda *args, **kwargs: None)
    slug = "demo-old-%s" % uuid.uuid4().hex[:8]
    original = settings.demo_tenant_slug
    object.__setattr__(settings, "demo_tenant_slug", slug)
    try:
        with SessionLocal() as db:
            tenant, ids, custom_id = _old_roster_tenant(db, slug)
            ensure_pack_demo(db, "real_estate")
            _assert_renamed(db, tenant, ids, custom_id)
            ensure_pack_demo(db, "real_estate")  # idempotent re-run
            _assert_renamed(db, tenant, ids, custom_id)
    finally:
        object.__setattr__(settings, "demo_tenant_slug", original)


@pytest.fixture()
def named_tenant(client):
    slug = "names-%s" % uuid.uuid4().hex[:8]
    with SessionLocal() as db:
        tenant = Tenant(slug=slug, name="Names Co", pack_key="real_estate")
        db.add(tenant)
        db.flush()
        for dept, names in EXPECTED.items():
            for name in names:
                db.add(Agent(tenant_id=tenant.id, name=name, department=dept,
                             role="agent", skills="", gender="", voice=""))
        db.commit()
        return tenant.id


@pytest.mark.parametrize("heard,expected", [
    ("Mohid", "Mohit"), ("Mohith", "Mohit"), ("Puja", "Pooja"),
    ("Dipak", "Deepak"), ("Ria", "Riya"), ("Silpa", "Shilpa"),
    ("Kabya", "Kavya"), ("Leha", "Neha"),  # acceptance example
])
def test_fuzzy_pronunciation_resolves(named_tenant, heard, expected):
    with SessionLocal() as db:
        agent, corrected = resolve_agent_detailed(db, named_tenant, heard)
        assert agent.name == expected
        assert corrected == heard


def test_exact_resolution_unchanged(named_tenant):
    with SessionLocal() as db:
        agent, corrected = resolve_agent_detailed(db, named_tenant, "Amit")
        assert agent.name == "Amit" and corrected is None
        assert resolve_agent(db, named_tenant, "amit").name == "Amit"


def test_unknown_and_ambiguous_rejected(named_tenant):
    with SessionLocal() as db:
        with pytest.raises(AgentResolutionError):
            resolve_agent(db, named_tenant, "Zzzunknown")
        with pytest.raises(AgentResolutionError):
            resolve_agent(db, named_tenant, "  ")
        # "Rah" is one edit from both Ram and Raj: never guess.
        with pytest.raises(AgentResolutionError):
            resolve_agent(db, named_tenant, "Rah")


def test_correction_say_back_instructions():
    text = build_instructions(
        {"name": "Neha", "role": "Lead responder", "department": "leads"},
        None, "real_estate", corrected_from="Leha")
    assert "Leha" in text and "Main Neha hoon" in text
