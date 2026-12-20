"""Input and response checks shared by the calling adapters."""

import re

from .base import Adapter, AdapterResult, IntegrationError

E164 = r"^\+[1-9][0-9]{1,14}$"


def phone(description: str) -> dict:
    return {"type": "string", "pattern": E164, "description": description}


def tool(
    name: str, description: str, properties: dict, required: tuple[str, ...]
) -> dict:
    return {
        "name": name,
        "description": description,
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": list(required),
            "additionalProperties": False,
        },
    }


def text(params: dict, name: str, provider: str, pattern: str | None = None) -> str:
    value = params.get(name)
    if (
        not isinstance(value, str)
        or not value.strip()
        or (pattern is not None and not re.fullmatch(pattern, value))
    ):
        raise IntegrationError(f"{provider}: invalid or missing {name}")
    return value


def account_segment(provider: str, value: str) -> str:
    # A provider-issued account identifier occupies a single URL path segment.
    return text({"account ID": value}, "account ID", provider, r"[A-Za-z0-9_-]+")


def accepted(
    adapter: Adapter, action: str, raw: dict, *reference_path: str
) -> AdapterResult:
    reference: object = raw
    for part in reference_path:
        reference = reference.get(part) if isinstance(reference, dict) else None
    if not isinstance(reference, str) or not reference.strip():
        raise IntegrationError(f"{adapter.key}: response missing call reference")
    return adapter.result(action, reference, raw)
