"""Input and response checks shared by the calling adapters."""

import re

import httpx

from .base import Adapter, AdapterResult, IntegrationError

E164 = r"^\+[1-9][0-9]{1,14}$"
_IDENTIFIER = r"[A-Za-z0-9_-]{1,128}"
_ISO_8601 = (
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})"
)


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


def optional_text(
    params: dict, name: str, provider: str, pattern: str | None = None
) -> str | None:
    """Validate a filter only when the caller supplied it."""
    if params.get(name) is None or params.get(name) == "":
        return None
    return text(params, name, provider, pattern)


def path_segment(provider: str, value: object, name: str) -> str:
    """Validate a provider-issued identifier that fills one URL path segment."""
    return text({name: value}, name, provider, _IDENTIFIER)


def count(params: dict, name: str, provider: str, minimum: int, maximum: int) -> int:
    """Validate an integer page size or result limit against the provider's range."""
    value = params.get(name)
    if isinstance(value, bool) or not isinstance(value, int):
        raise IntegrationError(f"{provider}: invalid {name}")
    if not minimum <= value <= maximum:
        raise IntegrationError(f"{provider}: invalid {name}")
    return value


def iso_datetime(params: dict, name: str, provider: str) -> str:
    value = text(params, name, provider)
    if not re.fullmatch(_ISO_8601, value):
        raise IntegrationError(f"{provider}: {name} must be an ISO 8601 timestamp")
    return value


def optional_iso(params: dict, name: str, provider: str) -> str | None:
    if params.get(name) is None or params.get(name) == "":
        return None
    return iso_datetime(params, name, provider)


def json_array(adapter: Adapter, response: httpx.Response) -> list:
    """Read a provider JSON array without exposing parse input on error."""
    try:
        data = response.json()
    except (ValueError, UnicodeError):
        raise IntegrationError(f"{adapter.key}: invalid JSON response") from None
    if not isinstance(data, list):
        raise IntegrationError(f"{adapter.key}: expected a JSON array")
    return data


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


def string_map(
    provider: str, value: object, name: str, *, entries: int = 20
) -> dict[str, str] | None:
    """Validate an optional provider metadata object of short string values."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise IntegrationError(f"{provider}: {name} must be an object")
    if len(value) > entries:
        raise IntegrationError(f"{provider}: {name} has too many entries")
    cleaned: dict[str, str] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not key.strip() or len(key) > 64:
            raise IntegrationError(f"{provider}: invalid {name} key")
        if isinstance(item, bool) or not isinstance(item, (str, int, float)):
            raise IntegrationError(f"{provider}: {name} values must be strings")
        cleaned[key] = str(item)
        if len(cleaned[key]) > 256:
            raise IntegrationError(f"{provider}: {name} value is too long")
    return cleaned


def https_url(provider: str, value: object, name: str) -> str:
    """Validate a callback URL the provider will POST to."""
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 2048
        or any(character.isspace() for character in value.strip())
    ):
        raise IntegrationError(f"{provider}: {name} must be an HTTPS URL")
    url = value.strip()
    if not url.startswith("https://") or len(url) == len("https://"):
        raise IntegrationError(f"{provider}: {name} must be an HTTPS URL")
    return url
