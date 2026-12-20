"""Agency specialist roster: specialist personas, playbooks and runbooks.

The data under `app/agency/data` is vendored from msitarzewski/agency-agents
(MIT licence, see `LICENSE-agency-agents.txt` in the same folder). It is
read-only catalogue data: nothing here calls a model, a connector or the
database.

The backend uses this catalogue in three places:

- `app.runtime` adds a specialist's persona to the system prompt of an office
  agent whose `Agent.specialist` column points at a roster slug.
- `app.agents.routes` puts the same persona in the voice-ask context.
- `app.agency.routes` exposes the roster, runbooks and playbooks over HTTP.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

DATA_DIR = Path(__file__).resolve().parent / "data"
SPECIALISTS_DIR = DATA_DIR / "specialists"

# Department keys come from app.taxonomy.DEPARTMENT_LIBRARY. Each list is a
# curated shortlist of roster slugs that fit that desk. The tests check every
# slug against the catalogue, so a typo cannot reach the API.
DEPARTMENT_RECOMMENDATIONS: Dict[str, List[str]] = {
    "admissions": ["study-abroad-advisor", "sales-discovery-coach"],
    "ads": ["paid-media-ppc-strategist", "paid-media-paid-social-strategist", "paid-media-creative-strategist"],
    "billing": ["finance-bookkeeper-controller", "accounts-payable-agent"],
    "calling": ["sales-discovery-coach", "sales-coach"],
    "compliance": ["support-legal-compliance-checker", "security-compliance-auditor"],
    "content": ["marketing-content-creator", "marketing-short-video-editing-coach"],
    "crm": ["sales-pipeline-analyst", "data-consolidation-agent"],
    "design": ["design-ui-designer", "design-visual-storyteller"],
    "dispatch": ["supply-chain-strategist"],
    "finance": ["finance-financial-analyst", "finance-bookkeeper-controller"],
    "followup": ["sales-account-strategist", "customer-success-manager"],
    "frontdesk": ["hospitality-guest-services", "healthcare-customer-service"],
    "inventory": ["supply-chain-strategist"],
    "kitchen": ["hospitality-guest-services"],
    "leads": ["sales-outreach", "sales-offer-lead-gen-strategist", "sales-discovery-coach"],
    "outreach": ["sales-outreach", "marketing-email-strategist", "marketing-social-media-strategist"],
    "people": ["recruitment-specialist", "hr-onboarding"],
    "procurement": ["supply-chain-strategist"],
    "production": ["operations-manager", "specialized-workflow-architect"],
    "quality": ["testing-reality-checker", "testing-evidence-collector"],
    "research": ["research-synthesist", "product-trend-researcher"],
    "scheduling": ["customer-success-manager", "project-management-meeting-notes-specialist"],
    "seo": ["marketing-seo-specialist", "marketing-ai-citation-strategist", "marketing-aeo-foundations"],
    "site": ["specialized-civil-engineer", "operations-manager"],
    "support": ["support-support-responder", "customer-service"],
}


def _read_json(name: str) -> Any:
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _all() -> List[Dict[str, Any]]:
    """Every specialist, loaded once from data/specialists/*.json."""
    rows: List[Dict[str, Any]] = []
    for path in sorted(SPECIALISTS_DIR.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        division = payload.get("division", path.stem)
        for agent in payload.get("agents", []):
            row = dict(agent)
            row["division"] = division
            rows.append(row)
    return rows


@lru_cache(maxsize=1)
def _by_slug() -> Dict[str, Dict[str, Any]]:
    return {agent["slug"]: agent for agent in _all()}


@lru_cache(maxsize=1)
def _haystacks() -> Dict[str, str]:
    out: Dict[str, str] = {}
    for agent in _all():
        body = " ".join((agent.get("sections") or {}).values())
        out[agent["slug"]] = " ".join([
            agent.get("slug", ""), agent.get("name", ""),
            agent.get("description", ""), agent.get("vibe", ""),
            agent.get("division", ""), body,
        ]).lower()
    return out


def _summary(agent: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "slug": agent.get("slug", ""),
        "division": agent.get("division", ""),
        "name": agent.get("name", ""),
        "description": agent.get("description", ""),
        "emoji": agent.get("emoji", ""),
        "color": agent.get("color", ""),
        "vibe": agent.get("vibe", ""),
        "sections": sorted((agent.get("sections") or {}).keys()),
    }


@lru_cache(maxsize=1)
def divisions() -> List[Dict[str, Any]]:
    raw = _read_json("divisions.json").get("divisions", {})
    counts: Dict[str, int] = {}
    for agent in _all():
        counts[agent["division"]] = counts.get(agent["division"], 0) + 1
    return [
        {"key": key, "label": meta.get("label", key),
         "icon": meta.get("icon", ""), "color": meta.get("color", ""),
         "count": counts.get(key, 0)}
        for key, meta in raw.items()
    ]


def list_specialists(division: Optional[str] = None,
                     query: Optional[str] = None) -> List[Dict[str, Any]]:
    """Summaries filtered by division key and a case-insensitive text query."""
    rows = _all()
    if division:
        rows = [agent for agent in rows if agent["division"] == division]
    if query and query.strip():
        needle = query.strip().lower()
        hay = _haystacks()
        rows = [agent for agent in rows if needle in hay[agent["slug"]]]
    return [_summary(agent) for agent in rows]


def get_specialist(slug: str) -> Optional[Dict[str, Any]]:
    return _by_slug().get(slug)


def _clip(text: str, limit: int) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[: max(0, limit - 4)].rsplit(" ", 1)[0].rstrip()
    return cut + " ..."


def persona_prompt(slug: str, max_chars: int = 1800) -> str:
    """Short system-prompt block for a roster specialist; "" when unknown."""
    agent = get_specialist(slug)
    if agent is None:
        return ""
    sections = agent.get("sections") or {}
    label = next((row["label"] for row in divisions()
                  if row["key"] == agent["division"]), agent["division"])
    head = "You are %s, a specialist from the %s division. %s" % (
        agent.get("name", slug), label, agent.get("description", ""))
    vibe = (agent.get("vibe") or "").strip()
    if vibe:
        head = head.rstrip() + " " + vibe
    parts = [head.strip()]
    for key, title in (("identity", "Identity and operating principles"),
                       ("mission", "Core mission"),
                       ("rules", "Critical rules"),
                       ("communication", "Communication style")):
        text = _clip(sections.get(key, ""), 700)
        if text:
            parts.append("## %s\n%s" % (title, text))
    return _clip("\n\n".join(parts), max_chars)


def recommended_for_department(department: str) -> List[Dict[str, Any]]:
    """Curated specialist summaries for an app.taxonomy department key."""
    rows: List[Dict[str, Any]] = []
    for slug in DEPARTMENT_RECOMMENDATIONS.get(department, []):
        agent = get_specialist(slug)
        if agent is not None:
            rows.append(_summary(agent))
    return rows


def default_specialist(department: str) -> str:
    """First curated slug for a department, or "" when there is none."""
    for slug in DEPARTMENT_RECOMMENDATIONS.get(department, []):
        if get_specialist(slug) is not None:
            return slug
    return ""


@lru_cache(maxsize=1)
def runbooks() -> List[Dict[str, Any]]:
    return list(_read_json("runbooks.json").get("runbooks", []))


def _roster_entry(slug: str) -> Dict[str, Any]:
    agent = get_specialist(slug)
    if agent is None:
        return {"slug": slug, "missing": True}
    return {"slug": slug, "name": agent.get("name", slug),
            "division": agent.get("division", ""),
            "description": agent.get("description", "")}


def get_runbook(slug: str) -> Optional[Dict[str, Any]]:
    """A runbook with every roster slug resolved to a specialist summary."""
    for row in runbooks():
        if row.get("slug") != slug:
            continue
        out = dict(row)
        groups: List[Dict[str, Any]] = []
        for group in row.get("roster", []):
            groups.append({
                "group": group.get("group", ""),
                "activation": group.get("activation", ""),
                "agents": [_roster_entry(item) for item in group.get("agents", [])],
            })
        out["roster"] = groups
        return out
    return None


@lru_cache(maxsize=1)
def _playbook_data() -> Dict[str, Any]:
    return _read_json("playbooks.json")


def playbooks() -> List[Dict[str, Any]]:
    return [{"slug": row.get("slug", ""), "order": row.get("order", 0),
             "title": row.get("title", ""),
             "chars": len(row.get("content", ""))}
            for row in _playbook_data().get("phases", [])]


def get_playbook(slug: str) -> Optional[Dict[str, Any]]:
    for row in _playbook_data().get("phases", []):
        if row.get("slug") == slug:
            return {"slug": row.get("slug", ""), "order": row.get("order", 0),
                    "title": row.get("title", ""),
                    "content": row.get("content", "")}
    return None


def guides() -> List[Dict[str, Any]]:
    data = _playbook_data().get("guides", {})
    return [{"key": key, "chars": len(text)} for key, text in data.items()]


def get_guide(key: str) -> Optional[Dict[str, Any]]:
    data = _playbook_data().get("guides", {})
    if key not in data:
        return None
    return {"key": key, "content": data[key]}
