"""One stage vocabulary for CRM write-back, and the contract every CRM adapter owes.

The platform tracks a lead through the same stages whatever CRM the tenant runs,
so it writes those stages back in one vocabulary:

    new -> contacted -> visit_scheduled -> visit_done -> negotiation
        -> closed_won / closed_lost

A provider's own stage names are the tenant's configuration, never a guess. Each
CRM adapter reads a canonical-to-provider mapping from its environment variable
and refuses a stage it has no mapping for, naming the variable to set, instead of
writing something plausible into the CRM. A mapping is validated once: every
canonical stage mapped, nothing unknown, no provider value used twice.

This module owns the vocabulary, the tool names, the input schema and the result
shape. The adapters own the provider call.
"""
from __future__ import annotations

import os
from typing import Any, Literal, Mapping

from .base import AdapterResult, IntegrationError

#: The stage a lead can be written back at. Spelled out as a Literal so every
#: adapter's input schema carries the enum; the tuple below must stay in step.
StageValue = Literal[
    "new",
    "contacted",
    "visit_scheduled",
    "visit_done",
    "negotiation",
    "closed_won",
    "closed_lost",
]

CANONICAL_STAGES: tuple[str, ...] = (
    "new",
    "contacted",
    "visit_scheduled",
    "visit_done",
    "negotiation",
    "closed_won",
    "closed_lost",
)

assert StageValue.__args__ == CANONICAL_STAGES, "StageValue drifted from CANONICAL_STAGES"

UPDATE_TOOL = "update_lead_stage"
LIST_TOOL = "list_lead_stages"

#: Environment variable each adapter reads its canonical-to-provider mapping from.
STAGE_MAP_ENV = {
    "salesforce": "SALESFORCE_STAGE_MAP",
    "leadsquared": "LEADSQUARED_STAGE_MAP",
    "hubspot": "HUBSPOT_STAGE_MAP",
    "zoho_crm": "ZOHO_CRM_STAGE_MAP",
}


class StageMapError(ValueError):
    """A configured stage mapping is unusable; the adapter refuses to guess."""


def update_tool_name(adapter_key: str) -> str:
    return f"{adapter_key}_{UPDATE_TOOL}"


def list_tool_name(adapter_key: str) -> str:
    return f"{adapter_key}_{LIST_TOOL}"


def parse_stage_map(raw: str) -> dict[str, str]:
    """Parse ``"new=New Lead;visit_done=Working"`` into a validated mapping."""
    mapping: dict[str, str] = {}
    for item in (raw or "").split(";"):
        entry = item.strip()
        if not entry:
            continue
        stage, _, value = entry.partition("=")
        stage, value = stage.strip(), value.strip()
        if not stage or not value:
            raise StageMapError(f"stage mapping entry {entry!r} is not stage=value")
        if stage not in CANONICAL_STAGES:
            raise StageMapError(f"unknown canonical stage {stage!r}")
        if stage in mapping:
            raise StageMapError(f"stage {stage!r} is mapped twice")
        mapping[stage] = value
    if mapping:
        missing = [stage for stage in CANONICAL_STAGES if stage not in mapping]
        if missing:
            raise StageMapError("unmapped stages: " + ", ".join(missing))
        values = list(mapping.values())
        if len(values) != len(set(values)):
            raise StageMapError("two canonical stages share one provider value")
    return mapping


def stage_map(adapter_key: str) -> dict[str, str]:
    """The tenant's mapping for one adapter, read fresh from the environment."""
    env_name = STAGE_MAP_ENV.get(adapter_key, f"{adapter_key.upper()}_STAGE_MAP")
    try:
        return parse_stage_map(os.getenv(env_name, ""))
    except StageMapError as error:
        raise IntegrationError(f"{adapter_key}: invalid {env_name}: {error}") from None


def resolve_stage(adapter_key: str, mapping: Mapping[str, str], stage: Any) -> str:
    """The provider's value for one canonical stage, or a refusal that names the fix."""
    if not isinstance(stage, str) or stage not in CANONICAL_STAGES:
        raise IntegrationError(
            f"{adapter_key}: unknown stage; use one of {', '.join(CANONICAL_STAGES)}")
    if not mapping:
        env_name = STAGE_MAP_ENV.get(adapter_key, f"{adapter_key.upper()}_STAGE_MAP")
        raise IntegrationError(
            f"{adapter_key}: no stage mapping configured; set {env_name} to "
            "canonical=provider pairs for every stage")
    if stage not in mapping:
        raise IntegrationError(
            f"{adapter_key}: stage {stage!r} has no provider value in "
            f"{STAGE_MAP_ENV.get(adapter_key, 'the stage mapping')}")
    return mapping[stage]


def update_schema(lead_field: str = "lead_id") -> dict:
    """Input schema for ``{adapter}_update_lead_stage``."""
    return {
        "type": "object",
        "additionalProperties": False,
        "required": [lead_field, "stage"],
        "properties": {
            lead_field: {
                "type": "string",
                "minLength": 1,
                "description": "The CRM record to write the stage to.",
            },
            "stage": {
                "type": "string",
                "enum": list(CANONICAL_STAGES),
                "description": "Canonical pipeline stage; the adapter maps it onto the provider's own value.",
            },
        },
    }


def writeback_result(adapter_key: str, action: str, lead_id: str, stage: str,
                     provider_value: str, raw: dict[str, Any]) -> AdapterResult:
    """The one result shape a stage write-back returns, whatever the provider."""
    return AdapterResult(
        ok=True,
        provider=adapter_key,
        action=action,
        reference=lead_id,
        raw={
            "lead_id": lead_id,
            "stage": stage,
            "provider_stage": provider_value,
            "provider": adapter_key,
            "response": raw,
        },
    )
