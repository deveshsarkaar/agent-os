"""Departments, agent templates and connectors."""
import uuid
from typing import Any, Dict, List, Optional

DEPARTMENTS: List[Dict[str, Any]] = [
    {"id": "research", "name": "Research", "color": "#cdbcff", "x": 0, "y": 0},
    {"id": "scripts", "name": "Scripts", "color": "#b9e2ff", "x": 1, "y": 0},
    {"id": "creative", "name": "Creative", "color": "#ffd1e8", "x": 2, "y": 0},
    {"id": "social", "name": "Social", "color": "#c8f0d9", "x": 3, "y": 0},
    {"id": "outreach", "name": "Outreach", "color": "#ffe7b9", "x": 0, "y": 1},
    {"id": "ads", "name": "Ads", "color": "#dcf3b9", "x": 1, "y": 1},
    {"id": "seo", "name": "SEO / AEO", "color": "#c1eaff", "x": 2, "y": 1},
    {"id": "support", "name": "Support", "color": "#ffcaca", "x": 3, "y": 1},
]

CONNECTORS: List[Dict[str, str]] = [
    {"id": "whatsapp", "name": "WhatsApp Business", "kind": "messaging"},
    {"id": "gmail", "name": "Gmail", "kind": "email"},
    {"id": "telegram", "name": "Telegram", "kind": "messaging"},
    {"id": "instagram", "name": "Instagram", "kind": "social"},
    {"id": "linkedin", "name": "LinkedIn", "kind": "social"},
    {"id": "meta_ads", "name": "Meta Ads", "kind": "ads"},
    {"id": "google_ads", "name": "Google Ads", "kind": "ads"},
    {"id": "website", "name": "Website chat", "kind": "web"},
]

TEMPLATES: Dict[str, List[Dict[str, Any]]] = {
    "research": [
        {"role": "Lead researcher", "skills": ["lead discovery", "company enrichment"]},
        {"role": "Competitor researcher", "skills": ["competitor scan", "offer gaps"]},
    ],
    "scripts": [{"role": "Script writer", "skills": ["hooks", "short form scripts"]}],
    "creative": [{"role": "Creative designer", "skills": ["avatar video", "thumbnails"]}],
    "social": [
        {"role": "Social manager", "skills": ["posting", "comment replies"]},
        {"role": "Publisher", "skills": ["scheduling", "cross posting"]},
    ],
    "outreach": [
        {"role": "Outreach agent", "skills": ["personalised first touch", "follow ups"]},
        {"role": "Caller", "skills": ["ai calling", "visit booking"]},
    ],
    "ads": [{"role": "Ads operator", "skills": ["campaign build", "budget guardrails"]}],
    "seo": [{"role": "Answer engine analyst", "skills": ["seo", "aeo", "geo", "veo"]}],
    "support": [{"role": "Support agent", "skills": ["faq replies", "escalation"]}],
}

_AGENTS: Dict[str, Dict[str, Any]] = {}


def add_agent(name: str, department: str, role: str, connector: str) -> Dict[str, Any]:
    agent_id = "ag_" + uuid.uuid4().hex[:8]
    skills = next(
        (t["skills"] for t in TEMPLATES.get(department, []) if t["role"] == role),
        ["general assistance"],
    )
    agent = {
        "id": agent_id,
        "name": name,
        "department": department,
        "role": role,
        "connector": connector,
        "status": "idle",
        "current_task": "Waiting for work",
        "skills": skills,
        "stats": {"done_today": 0, "failed_today": 0},
    }
    _AGENTS[agent_id] = agent
    return agent


def list_agents() -> List[Dict[str, Any]]:
    return list(_AGENTS.values())


def get_agent(agent_id: str) -> Optional[Dict[str, Any]]:
    return _AGENTS.get(agent_id)


def set_status(agent_id: str, status: str, task: str) -> Optional[Dict[str, Any]]:
    agent = _AGENTS.get(agent_id)
    if agent is None:
        return None
    agent["status"] = status
    agent["current_task"] = task
    return agent


def seed() -> None:
    seed_agents = [
        ("research", "Nia", "Lead researcher", "website"),
        ("scripts", "Ravi", "Script writer", "gmail"),
        ("creative", "Meera", "Creative designer", "instagram"),
        ("social", "Arjun", "Social manager", "instagram"),
        ("outreach", "Sana", "Outreach agent", "whatsapp"),
        ("ads", "Kabir", "Ads operator", "meta_ads"),
        ("seo", "Isha", "Answer engine analyst", "website"),
        ("support", "Dev", "Support agent", "whatsapp"),
    ]
    if not _AGENTS:
        for department, name, role, connector in seed_agents:
            add_agent(name=name, department=department, role=role, connector=connector)
