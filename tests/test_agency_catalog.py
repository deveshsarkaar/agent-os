"""Agency specialist roster: catalogue data and persona prompts."""
from types import SimpleNamespace

from app.agency import catalog
from app.runtime import _system_prompt


def test_divisions_have_specialists():
    rows = catalog.divisions()
    assert len(rows) == 18
    keys = {row["key"] for row in rows}
    assert {"engineering", "marketing", "sales", "security"} <= keys
    for row in rows:
        assert row["label"]
        assert row["count"] > 0


def test_specialist_catalogue_is_complete():
    rows = catalog.list_specialists()
    assert len(rows) >= 280
    slugs = [row["slug"] for row in rows]
    assert len(slugs) == len(set(slugs))
    first = catalog.get_specialist("engineering-frontend-developer")
    assert first is not None
    assert first["name"] == "Frontend Developer"
    assert first["sections"]["identity"]
    assert first["sections"]["mission"]


def test_specialist_search_and_division_filter():
    rows = catalog.list_specialists(division="marketing")
    assert rows
    assert all(row["division"] == "marketing" for row in rows)
    hits = catalog.list_specialists(query="instagram")
    assert any(row["slug"] == "marketing-instagram-curator" for row in hits)
    assert catalog.get_specialist("does-not-exist") is None


def test_persona_prompt_is_bounded_and_specific():
    prompt = catalog.persona_prompt("engineering-frontend-developer")
    assert "Frontend Developer" in prompt
    assert "Engineering division" in prompt
    assert len(prompt) <= 1800
    assert catalog.persona_prompt("does-not-exist") == ""


def test_department_recommendations_resolve():
    for department, slugs in catalog.DEPARTMENT_RECOMMENDATIONS.items():
        for slug in slugs:
            assert catalog.get_specialist(slug) is not None, (department, slug)
        assert catalog.recommended_for_department(department)
        assert catalog.default_specialist(department) == slugs[0]
    assert catalog.recommended_for_department("unknown-desk") == []
    assert catalog.default_specialist("unknown-desk") == ""


def test_runbooks_and_playbooks_resolve():
    books = catalog.runbooks()
    assert len(books) >= 4
    book = catalog.get_runbook("startup-mvp")
    assert book is not None
    slugs = [agent["slug"] for group in book["roster"] for agent in group["agents"]]
    assert slugs
    for slug in slugs:
        assert catalog.get_specialist(slug) is not None, slug
    assert catalog.get_runbook("nope") is None

    phases = catalog.playbooks()
    assert len(phases) == 7
    assert phases[0]["slug"] == "phase-0-discovery"
    detail = catalog.get_playbook("phase-0-discovery")
    assert detail is not None and detail["content"].strip()
    assert catalog.get_playbook("nope") is None
    assert catalog.get_guide("handoff_templates")["content"].strip()
    assert catalog.get_guide("nope") is None


def test_runtime_prompt_includes_specialist_persona():
    plain = SimpleNamespace(name="Nia", role="Lead responder", department="leads",
                            specialist="")
    assert "You are Nia" in _system_prompt(plain)
    assert "Frontend Developer" not in _system_prompt(plain)

    tuned = SimpleNamespace(name="Nia", role="Lead responder", department="leads",
                            specialist="sales-outreach")
    prompt = _system_prompt(tuned)
    assert prompt.startswith("You are Nia")
    assert catalog.persona_prompt("sales-outreach") in prompt

    unknown = SimpleNamespace(name="Nia", role="Lead responder", department="leads",
                              specialist="no-such-specialist")
    assert _system_prompt(unknown) == _system_prompt(plain)
