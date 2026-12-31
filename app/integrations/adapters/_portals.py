"""Shared lead-ingest contract for real-estate portal webhooks.

Each portal pushes buyer enquiries to a seller's webhook in its own shape. This
module verifies the delivery (the shared token in the delivery URL, plus the
portal's HMAC signature once one is configured), maps the portal's field names
onto one canonical lead record and derives a stable dedupe key, so every portal
lands in the same downstream shape.

A signed delivery is checked three ways: the body is signed with the portal's
secret, the timestamp inside the signature window is fresh, and neither the
signature nor the resulting lead has been accepted before. Once a portal's
signature secret is configured, an unsigned delivery is refused: the token only
says which URL the portal called, the signature says the body is the portal's.

Portal timestamps without an offset are read as UTC. Callers that know the
delivery time should pass ``received_at`` explicitly.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import time
from datetime import datetime, timezone
from typing import Any, Mapping

from .base import Adapter, AdapterResult, IntegrationError, NotConfigured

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


DEFAULT_SIGNATURE_TOLERANCE_SECONDS = 300
"""How old a signed delivery may be before it is refused (five minutes)."""

FUTURE_SKEW_SECONDS = 60
"""How far ahead of this host a portal's clock may run."""

_SIGNATURE_ALGORITHM = "sha256"
_SHA256_HEX = re.compile(r"^[a-f0-9]{64}$")


class PortalWebhookRejected(IntegrationError):
    """A portal delivery failed authentication, freshness or replay checks.

    ``reason`` is a fixed code, never a value from the request, so it is safe to
    log and to hand back to the portal.
    """

    def __init__(self, portal: str, reason: str) -> None:
        super().__init__(f"{portal}: webhook rejected ({reason})")
        self.portal = portal
        self.reason = reason


def sign_delivery(secret: str, timestamp: int, raw_body: bytes | str) -> str:
    """Sign one delivery the way the portal does: HMAC-SHA256 over
    ``"<timestamp>.<raw body>"``, returned as lowercase hex.

    The timestamp is part of the signed material, so a captured signature cannot
    be replayed under a fresh timestamp.
    """
    body = raw_body.encode("utf-8") if isinstance(raw_body, str) else bytes(raw_body)
    material = b"%d." % int(timestamp) + body
    return hmac.new(secret.encode("utf-8"), material, hashlib.sha256).hexdigest()


_LEDGER: Any = None


def ledger() -> Any:
    """Process-local memory of signatures and lead keys already delivered.

    ``ReplayGuard`` is imported at call time on purpose: ``webhook_security``
    imports this package's ``base`` module, so importing it at module level here
    would close an import cycle whenever ``webhook_security`` is imported first.
    A single-process deployment is fully covered; behind several workers a shared
    store is required, exactly as ``ReplayGuard`` documents itself.
    """
    global _LEDGER
    if _LEDGER is None:
        from ..webhook_security import ReplayGuard

        _LEDGER = ReplayGuard(ttl_seconds=24 * 3600, max_entries=16384)
    return _LEDGER


def _header(headers: Mapping[str, str], name: str) -> str:
    wanted = name.lower()
    for key, value in headers.items():
        if isinstance(key, str) and key.lower() == wanted:
            return str(value).strip()
    return ""


def verify_delivery_signature(
    portal: str,
    headers: object,
    raw_body: object,
    *,
    secret: str,
    signature_header: str,
    timestamp_header: str,
    now: float | None = None,
    tolerance_seconds: int = DEFAULT_SIGNATURE_TOLERANCE_SECONDS,
    replay: Any = None,
) -> str:
    """Check one signed portal delivery and return the signature it carried.

    Raw bytes are required: a re-serialized payload no longer matches the
    signature the portal computed over what it actually sent.
    """
    if not isinstance(headers, Mapping):
        raise PortalWebhookRejected(portal, "invalid_headers")
    if isinstance(raw_body, str):
        raw = raw_body.encode("utf-8")
    elif isinstance(raw_body, (bytes, bytearray, memoryview)):
        raw = bytes(raw_body)
    else:
        raise PortalWebhookRejected(portal, "raw_body_required")
    provided = _header(headers, signature_header)
    if not provided:
        raise PortalWebhookRejected(portal, "missing_signature")
    algorithm, separator, digest = provided.partition("=")
    if separator:
        if algorithm.strip().lower() != _SIGNATURE_ALGORITHM:
            raise PortalWebhookRejected(portal, "unsupported_signature")
        provided = digest.strip().lower()
    else:
        provided = provided.lower()
    if not _SHA256_HEX.fullmatch(provided):
        raise PortalWebhookRejected(portal, "unsupported_signature")
    stamp = _header(headers, timestamp_header)
    if not stamp:
        raise PortalWebhookRejected(portal, "missing_timestamp")
    if not stamp.isdigit():
        raise PortalWebhookRejected(portal, "invalid_timestamp")
    timestamp = int(stamp)
    moment = time.time() if now is None else float(now)
    if moment - timestamp > tolerance_seconds:
        raise PortalWebhookRejected(portal, "stale_timestamp")
    if timestamp - moment > FUTURE_SKEW_SECONDS:
        raise PortalWebhookRejected(portal, "future_timestamp")
    if not hmac.compare_digest(sign_delivery(secret, timestamp, raw), provided):
        raise PortalWebhookRejected(portal, "bad_signature")
    guard = replay if replay is not None else ledger()
    if not guard.accept(f"{portal}:{provided}"):
        raise PortalWebhookRejected(portal, "replayed")
    return provided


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
    signature_env = ""
    signature_header = ""
    timestamp_header = ""
    aliases: dict[str, tuple[str, ...]] = {}

    def tools(self) -> list[dict]:
        return [
            {
                "name": self.action,
                "description": (
                    f"Verify and map one {self.source} lead webhook delivery onto "
                    "the canonical lead record, with a stable dedupe key and a "
                    "duplicate flag for a lead already delivered."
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
                        "headers": {
                            "type": "object",
                            "description": (
                                "Request headers as received. Required for a signed "
                                "delivery: the signature and timestamp headers are "
                                "read from here."
                            ),
                        },
                        "raw_body": {
                            "type": "string",
                            "description": (
                                "The exact request body as received. Required for a "
                                "signed delivery: a re-serialized payload no longer "
                                "matches the signature the portal computed."
                            ),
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
        signed = self._verify_signature(params)
        lead = self._lead(self._fields(params), params.get("received_at"))
        lead["signature_verified"] = signed
        lead["duplicate"] = not ledger().accept(lead["dedupe_key"])
        return self.result(action, lead["dedupe_key"], lead)

    def _verify(self, token: object) -> None:
        expected = self.secret(self.token_env)
        if not isinstance(token, str) or not hmac.compare_digest(token, expected):
            raise IntegrationError(f"{self.key}: invalid webhook token")

    def _signature_secret(self) -> str:
        """The portal's signature secret, or "" when signing is not configured."""
        if not self.signature_env:
            return ""
        try:
            return self.secret(self.signature_env)
        except NotConfigured:
            return ""

    def _verify_signature(self, params: dict) -> bool:
        """Check the portal's signature; report whether the delivery was signed.

        Once the signature secret is configured an unsigned delivery is refused,
        because the token alone only proves which URL the portal called. Until
        then a token-only delivery is accepted and flagged as unsigned, so an
        operator can turn signing on without a silent gap.
        """
        headers = params.get("headers")
        raw_body = params.get("raw_body")
        secret = self._signature_secret()
        if not secret:
            if headers is not None or raw_body is not None:
                raise IntegrationError(
                    f"{self.key}: webhook signature secret is not configured"
                )
            return False
        if headers is None and raw_body is None:
            raise PortalWebhookRejected(self.key, "missing_signature")
        verify_delivery_signature(
            self.key,
            headers,
            raw_body,
            secret=secret,
            signature_header=self.signature_header,
            timestamp_header=self.timestamp_header,
        )
        return True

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
