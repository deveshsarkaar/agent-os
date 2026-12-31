"""Shared lead-ingest contract for real-estate portal webhooks.

Each portal pushes buyer enquiries to a seller's webhook in its own shape. This
module verifies the delivery token, maps the portal's field names onto one
canonical lead record and derives a stable dedupe key, so every portal lands in
the same downstream shape.

Portal timestamps without an offset are read as UTC. Callers that know the
delivery time should pass ``received_at`` explicitly.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from datetime import datetime, timezone
from typing import Any

from .base import Adapter, AdapterResult, IntegrationError

_EMAIL = re.compile(r"[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,24}")
_AMOUNT = re.compile(
    r"(?P<number>\d+(?:\.\d+)?)\s*"
    r"(?P<unit>crores?|cr|lakhs?|lacs?|lac|l|thousands?|k)?",
    re.IGNORECASE,
)
_UNITS = {
    "cr": 10_000_000,
    "crore": 10_000_000,
    "crores": 10_000_000,
    "l": 100_000,
    "lac": 100_000,
    "lacs": 100_000,
    "lakh": 100_000,
    "lakhs": 100_000,
    "k": 1_000,
    "thousand": 1_000,
    "thousands": 1_000,
}
_WRAPPERS = ("data", "lead", "payload", "enquiry", "inquiry", "query", "result")
_TIME_FORMATS = (
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%d/%m/%Y %H:%M:%S",
    "%d-%m-%Y %H:%M:%S",
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%d-%m-%Y",
)


def normalize_phone(value: object) -> str | None:
    """Read an Indian portal phone number as E.164, or None when unusable."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return None
    raw = str(value).strip()
    if not raw:
        return None
    cleaned = re.sub(r"[^\d+]", "", raw)
    if cleaned.count("+") > 1 or ("+" in cleaned and not cleaned.startswith("+")):
        return None
    digits = cleaned.lstrip("+")
    if not digits.isdigit():
        return None
    if cleaned.startswith("+"):
        return f"+{digits}" if 8 <= len(digits) <= 15 else None
    if len(digits) == 10:
        return f"+91{digits}"
    if len(digits) == 11 and digits.startswith("0"):
        return f"+91{digits[1:]}"
    if len(digits) == 12 and digits.startswith("91"):
        return f"+{digits}"
    return f"+{digits}" if 8 <= len(digits) <= 15 else None


def normalize_email(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    candidate = value.strip().lower()
    return candidate if _EMAIL.fullmatch(candidate) else None


def parse_amount(value: object) -> int | None:
    """Read one Indian budget figure such as '4500000', '45,00,000' or '1.2 Cr'."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value) if value > 0 else None
    if not isinstance(value, str):
        return None
    match = _AMOUNT.search(value.replace(",", ""))
    if match is None:
        return None
    unit = _UNITS.get((match.group("unit") or "").lower(), 1)
    amount = int(round(float(match.group("number")) * unit))
    return amount if amount > 0 else None


def parse_budget(value: object) -> tuple[int | None, int | None]:
    """Read a budget or budget range, in rupees, as (low, high)."""
    if not isinstance(value, str):
        amount = parse_amount(value)
        return (amount, amount)
    parts = [part for part in re.split(r"\s*(?:-|to|–|—)\s*", value.replace(",", "")) if part.strip()]
    if not parts:
        return (None, None)
    trailing = _AMOUNT.search(parts[-1])
    shared = _UNITS.get((trailing.group("unit") or "").lower(), 1) if trailing else 1
    amounts = []
    for part in parts:
        match = _AMOUNT.search(part)
        if match is None:
            continue
        unit = _UNITS.get((match.group("unit") or "").lower(), shared)
        amount = int(round(float(match.group("number")) * unit))
        if amount > 0:
            amounts.append(amount)
    if not amounts:
        return (None, None)
    return (min(amounts), max(amounts))


def dedupe_key(
    source: str,
    phone: str | None,
    email: str | None,
    external_id: str | None,
    property_ref: str | None,
) -> tuple[str, str]:
    """Return (key, basis) so a repeated enquiry lands on the same lead."""
    property_key = _slug(property_ref) or "any"
    if phone:
        basis, value = "phone", phone
    elif email:
        basis, value = "email", email
    else:
        basis, value = "external_id", external_id or ""
    material = f"{source}|{basis}|{value}|{property_key}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest(), basis


def parse_received_at(value: object, explicit: object = None) -> str:
    """Read an arrival time as ISO 8601 UTC, falling back to now."""
    for candidate in (explicit, value):
        stamp = _timestamp(candidate)
        if stamp is not None:
            return stamp
    return _iso(datetime.now(timezone.utc))


def _timestamp(value: object) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return _from_epoch(float(value))
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.isdigit():
        return _from_epoch(float(text))
    if text.endswith("Z") or re.search(r"[+-]\d{2}:\d{2}$", text):
        try:
            return _iso(datetime.fromisoformat(text.replace("Z", "+00:00")))
        except ValueError:
            return None
    for pattern in _TIME_FORMATS:
        try:
            parsed = datetime.strptime(text, pattern)
        except ValueError:
            continue
        return _iso(parsed.replace(tzinfo=timezone.utc))
    return None


def _from_epoch(value: float) -> str | None:
    if value <= 0:
        return None
    seconds = value / 1000 if value > 100_000_000_000 else value
    try:
        return _iso(datetime.fromtimestamp(seconds, tz=timezone.utc))
    except (OverflowError, OSError, ValueError):
        return None


def _iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return (
        value.astimezone(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _slug(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return "-".join(re.findall(r"[a-z0-9]+", value.lower()))


def _clean(value: object) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    text = str(value).strip()
    text = re.sub(r"\s+", " ", text)
    return text[:500] or None


def _identifier(value: object) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    text = str(value).strip()
    return text[:128] or None


def _pick(fields: dict[str, Any], names: tuple[str, ...]) -> object:
    for name in names:
        value = fields.get(name.lower())
        if isinstance(value, str) and value.strip():
            return value
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return value
    return None


class PortalLeadAdapter(Adapter):
    """Verify one portal's webhook delivery and map it onto a canonical lead."""

    department = "lead_research"
    source = ""
    action = ""
    token_env = ""
    aliases: dict[str, tuple[str, ...]] = {}

    def tools(self) -> list[dict]:
        return [
            {
                "name": self.action,
                "description": (
                    f"Verify and map one {self.source} lead webhook delivery onto "
                    "the canonical lead record, with a stable dedupe key."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "token": {
                            "type": "string",
                            "description": (
                                "Shared webhook token the portal presents in the "
                                "delivery URL or Authorization header."
                            ),
                        },
                        "payload": {
                            "type": "object",
                            "description": (
                                "Parsed JSON body of the delivery. Omit for portals "
                                "that deliver leads as URL parameters."
                            ),
                        },
                        "query": {
                            "type": "object",
                            "description": "URL query parameters of the delivery.",
                        },
                        "received_at": {
                            "type": "string",
                            "description": (
                                "ISO 8601 arrival time. Defaults to the payload's "
                                "own timestamp, then to now (UTC)."
                            ),
                        },
                    },
                    "required": ["token"],
                    "additionalProperties": False,
                },
            }
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        self._verify(params.get("token"))
        lead = self._lead(self._fields(params), params.get("received_at"))
        return self.result(action, lead["dedupe_key"], lead)

    def _verify(self, token: object) -> None:
        expected = self.secret(self.token_env)
        if not isinstance(token, str) or not hmac.compare_digest(token, expected):
            raise IntegrationError(f"{self.key}: invalid webhook token")

    def _fields(self, params: dict) -> dict[str, Any]:
        merged: dict[str, Any] = {}
        for name in ("payload", "query"):
            value = params.get(name)
            if value is None:
                continue
            if not isinstance(value, dict):
                raise IntegrationError(f"{self.key}: {name} must be an object")
            for key, item in value.items():
                if isinstance(key, str) and key.strip():
                    merged.setdefault(key.strip().lower(), item)
        for wrapper in _WRAPPERS:
            nested = merged.get(wrapper)
            if isinstance(nested, dict):
                for key, item in nested.items():
                    if isinstance(key, str) and key.strip():
                        merged.setdefault(key.strip().lower(), item)
        return merged

    def _lead(self, fields: dict[str, Any], received_at: object) -> dict:
        values = {
            name: _pick(fields, aliases) for name, aliases in self.aliases.items()
        }
        phone = normalize_phone(values.get("phone"))
        email = normalize_email(values.get("email"))
        external = _identifier(values.get("external_lead_id"))
        if phone is None and email is None and external is None:
            raise IntegrationError(f"{self.key}: payload has no contactable lead")
        if received_at is not None and _timestamp(received_at) is None:
            raise IntegrationError(f"{self.key}: invalid received_at")
        budget_min, budget_max = parse_budget(values.get("budget"))
        low = parse_amount(values.get("budget_min"))
        high = parse_amount(values.get("budget_max"))
        if budget_min is None:
            budget_min = low
        if budget_max is None:
            budget_max = high
        property_ref = _clean(values.get("property_ref"))
        key, basis = dedupe_key(
            self.source, phone, email, external, property_ref
        )
        return {
            "source": self.source,
            "external_lead_id": external,
            "name": _clean(values.get("name")),
            "phone": phone,
            "email": email,
            "property_ref": property_ref,
            "property_type": _clean(values.get("property_type")),
            "configuration": _clean(values.get("configuration")),
            "locality": _clean(values.get("locality")),
            "city": _clean(values.get("city")),
            "budget_min": budget_min,
            "budget_max": budget_max,
            "message": _clean(values.get("message")),
            "received_at": parse_received_at(values.get("received_at"), received_at),
            "dedupe_key": key,
            "dedupe_basis": basis,
        }
