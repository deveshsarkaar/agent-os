"""IT services pack + Propvance demo roster contract."""
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.db import Base
from app.demo.company import PROFILE, company_profile, ensure_it_company_demo
from app.models import Agent, Tenant
from app.packs import load_pack, validate_pack

EXPECTED = {"lead_research": 20, "outreach": 18, "calling": 12,
            "sales": 15, "content": 10}


def test_it_services_pack_shape():
    pack = validate_pack(load_pack("it_services"))
    assert pack["key"] == "it_services"
    assert pack["currency"] == "INR" and pack["timezone"] == "Asia/Kolkata"
    assert 4 <= len(pack["kpis"]) <= 6
    counts = {d["key"]: len(d["agents"]) for d in pack["departments"]}
    assert counts == EXPECTED
    assert "leads" not in counts
    names = [a["name"] for d in pack["departments"] for a in d["agents"]]
    assert len(names) == 75 and len(set(names)) == 75
    for dept in pack["departments"]:
        assert dept["id"] == dept["key"] and dept["name"]
        for agent in dept["agents"]:
            assert agent["id"] and agent["role"]
            assert agent["skills"] and agent["tools"]


def _db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine)()


def test_demo_roster_exactly_75_and_idempotent():
    db = _db()
    tenant = Tenant(slug=settings.demo_tenant_slug, name="Demo Company",
                    pack_key="real_estate")
    db.add(tenant)
    db.flush()
    db.add(Agent(tenant_id=tenant.id, name="Old Agent",
                 department="leads", role="Lead responder"))
    db.commit()

    ensure_it_company_demo(db)
    ensure_it_company_demo(db)

    tenant = db.scalar(select(Tenant).where(
        Tenant.slug == settings.demo_tenant_slug))
    assert tenant.pack_key == "it_services"
    assert tenant.name == PROFILE["name"]
    agents = db.scalars(select(Agent).where(
        Agent.tenant_id == tenant.id)).all()
    assert len(agents) == 75
    counts = {}
    for agent in agents:
        counts[agent.department] = counts.get(agent.department, 0) + 1
    assert counts == EXPECTED
    assert all(a.name != "Old Agent" for a in agents)
    total = db.scalar(select(func.count()).select_from(Agent).where(
        Agent.tenant_id == tenant.id))
    assert total == 75
    profile = company_profile(tenant)
    assert profile["brand_name"] == "Propvance"
    assert profile["owner_name"] == "Devesh"
    assert profile["initials"] == "DJ"
    assert profile["industry_label"] == "IT Solutions"
