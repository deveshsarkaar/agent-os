"""Real-estate department workflows.

Each department dispatch is a real orchestrator WorkflowRun; the shared
worker executes the steps against the tenant's own agents. Sending remains
approval-gated. Only real-estate departments are accepted for this pack.
"""
from typing import Dict, List, Tuple

from .. import orchestrator

# department -> (workflow_key, steps)
DEPARTMENT_WORKFLOWS: Dict[str, Tuple[str, List[str]]] = {
    "leads": ("re_leads", ["research", "qualify", "draft"]),
    "calling": ("re_calling", ["call"]),
    "followup": ("re_followup", ["follow_up"]),
    "crm": ("re_crm", ["crm_update"]),
    "outreach": ("re_outreach", ["draft", "send"]),
    "content": ("re_content", ["content"]),
}

# workflow step -> department that owns it for a real-estate tenant.
STEP_DEPARTMENTS: Dict[str, str] = {
    "research": "leads",
    "qualify": "leads",
    "draft": "outreach",
    "outreach": "outreach",
    "send": "outreach",
    "call": "calling",
    "follow_up": "followup",
    "crm_update": "crm",
    "content": "content",
}

WORKFLOW_LABELS: Dict[str, str] = {
    "re_leads": "Real Estate Leads",
    "re_calling": "Real Estate Calling",
    "re_followup": "Real Estate Follow-up",
    "re_crm": "Real Estate CRM",
    "re_outreach": "Real Estate Outreach",
    "re_content": "Real Estate Content",
}


def register() -> None:
    for workflow_key, steps in DEPARTMENT_WORKFLOWS.values():
        orchestrator.WORKFLOWS[workflow_key] = list(steps)


register()
