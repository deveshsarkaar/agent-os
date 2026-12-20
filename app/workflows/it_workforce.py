"""Propvance IT workforce workflows: one real workflow per department.

Each dispatch enqueues a WorkflowRun through the existing orchestrator;
the worker executes its steps with the configured provider. The outreach
workflow ends in ``send``, which stays approval-gated like the existing
outreach workflow.
"""
from typing import Dict, List, Tuple

from .. import orchestrator

# department -> (workflow_key, steps)
DEPARTMENT_WORKFLOWS: Dict[str, Tuple[str, List[str]]] = {
    "lead_research": ("it_lead_research", ["research"]),
    "outreach": ("it_outreach", ["draft", "send"]),
    "calling": ("it_calling", ["call"]),
    "sales": ("it_sales", ["qualify", "proposal"]),
    "content": ("it_content", ["content"]),
}

# workflow step -> department that owns it (also covers the pre-existing
# outreach workflow: research/qualify/draft/send).
STEP_DEPARTMENTS: Dict[str, str] = {
    "research": "lead_research",
    "draft": "outreach",
    "outreach": "outreach",
    "send": "outreach",
    "call": "calling",
    "qualify": "sales",
    "proposal": "sales",
    "content": "content",
}


def register() -> None:
    for workflow_key, steps in DEPARTMENT_WORKFLOWS.values():
        orchestrator.WORKFLOWS[workflow_key] = list(steps)


register()
