"""Canonical call-status events for the Vapi and Exotel calling adapters.

Both providers push a callback when a call changes state, and their payloads
share nothing: Vapi posts a JSON server message carrying a ``call`` object and
its own status vocabulary, Exotel posts a form or JSON callback with
``CallSid`` and one terminal status. Both providers retry a delivery, so the
same callback can arrive twice.

This module gives the two adapters one contract:

* ``body`` is the exact raw request body, and it is verified through the shared
  webhook contract in :mod:`app.integrations.webhook_security` (signature or
  shared secret over those bytes, the provider's signed timestamp inside its
  tolerance window, and a replay guard keyed on the provider's own event
  identity) before any field in it is trusted.
* The verified payload is mapped onto one canonical call event that names the
  call, the lead it belongs to and the CRM activity a sync should record.
* ``event_key`` is derived from the provider, the call, the event and the
  provider's own reason, so a retried delivery maps to the same key. A delivery
  the replay guard has already accepted is acknowledged with ``duplicate:
  true`` rather than rejected: both providers retry a callback, and a retry is
  not an attack.

Times stay exactly as the provider states them. Vapi sends ISO 8601 with an
offset; Exotel sends account-local wall-clock time with no offset. The
canonical event keeps that string instead of inventing a zone, and
``occurred_at`` is UTC only when the payload itself carries an offset.

Provider notes, from each provider's own documentation:

* Vapi server messages are ``{"message": {"type": ..., "call": {...}}}``.
  ``status-update`` carries one of ``scheduled``, ``queued``, ``ringing``,
  ``in-progress``, ``forwarding`` or ``ended``; ``end-of-call-report`` carries
  ``endedReason``, ``startedAt``, ``endedAt``, ``cost``, ``artifact``
  (recording, transcript, structured outputs), ``analysis`` and
  ``message.timestamp`` in Unix milliseconds. A report is sent for calls that
  never connect, with empty conversation fields.
* Exotel's voice ``StatusCallback`` carries ``CallSid``, ``DateUpdated``,
  ``Status`` (``completed``, ``failed``, ``busy``, ``no-answer``) and
  ``RecordingUrl`` by default, plus ``EventType`` (``terminal`` or
  ``answered``), ``From``, ``To``, ``StartTime``, ``EndTime``,
  ``ConversationDuration``, ``Direction``, ``CustomField`` and ``Legs`` when
  the call subscribed to those events. Its body defaults to form encoding; a
  call created with ``StatusCallbackContentType=application/json`` receives
  JSON instead.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qs

from ..webhook_security import ReplayGuard, WebhookRejected, verify_webhook
from ._calling import text, tool
from ._portals import normalize_phone
from .base import AdapterResult, IntegrationError

DISPOSITIONS = (
    "in_progress",
    "connected",
    "no_answer",
    "busy",
    "voicemail",
    "failed",
    "unknown",
)

#: What a CRM sync should do with each disposition. These are canonical values,
#: not a provider's picklist: the CRM adapter maps them onto its own stages.
SUGGESTED_LEAD_STATUS = {
    "connected": "contacted",
    "voicemail": "attempted",
    "no_answer": "attempted",
    "busy": "attempted",
    "failed": "unreachable",
}

_VAPI_PENDING = frozenset({"scheduled", "queued", "ringing", "forwarding"})
_VAPI_LIVE = frozenset({"in-progress", "ongoing"})
# Vapi's ended reasons are open-ended strings. These keyword groups are the
# documented families that change what a call meant, checked in this order.
_VAPI_NO_ANSWER = ("no-answer", "no_answer", "did-not-answer", "didnt-answer", "not-answered")
_VAPI_BUSY = ("busy",)
_VAPI_VOICEMAIL = ("voicemail", "answering-machine", "machine-detected")
_VAPI_FAILED = ("failed", "error", "invalid", "rejected", "declined", "blocked", "unauthorized")

_EXOTEL_CONNECTED = frozenset({"completed"})
_EXOTEL_BUSY = frozenset({"busy"})
_EXOTEL_NO_ANSWER = frozenset({"no-answer", "no_answer"})
_EXOTEL_FAILED = frozenset({"failed", "canceled"})

_OFFSET = re.compile(r"(?:Z|[+-]\d{2}:\d{2})$")
_FORM_TOLERANCE_SECONDS = 300
_FORM_CONTENT_TYPES = frozenset(
    {"form", "application/x-www-form-urlencoded", "multipart/form-data"}
)


def parse_body(key: str, body: str, content_type: object = None) -> dict[str, Any]:
    """Read a callback body as a field map, from JSON or form encoding.

    Signatures cover the exact bytes, so the caller passes the raw body and this
    function only parses it: JSON when the body is an object, form encoding when
    it carries ``name=value`` pairs, or whatever ``content_type`` states.
    """
    raw = body.strip()
    kind = content_type.strip().lower() if isinstance(content_type, str) else ""
    if kind in {"", "auto"}:
        kind = "json" if raw.startswith("{") else "form"
    if kind in {"json", "application/json"}:
        try:
            data = json.loads(raw)
        except ValueError:
            raise IntegrationError(f"{key}: invalid JSON body") from None
        if not isinstance(data, dict):
            raise IntegrationError(f"{key}: expected a JSON object")
        return data
    if kind in _FORM_CONTENT_TYPES:
        fields = parse_qs(raw, keep_blank_values=True)
        return {name: (values[-1] if values else "") for name, values in fields.items()}
    raise IntegrationError(f"{key}: unsupported content type")


def vapi_call_event(key: str, payload: dict, received_at: object = None) -> dict:
    """Map one Vapi ``status-update`` or ``end-of-call-report`` onto a call event."""
    message = payload.get("message")
    if not isinstance(message, dict):
        message = payload
    kind = _text(message.get("type")) or _text(payload.get("type"))
    if kind not in {"status-update", "end-of-call-report"}:
        raise IntegrationError(f"{key}: unsupported event type")
    call = message.get("call") if isinstance(message.get("call"), dict) else {}
    call_id = _identifier(call.get("id")) or _identifier(message.get("callId"))
    if call_id is None:
        raise IntegrationError(f"{key}: payload has no call id")
    status = _text(message.get("status")) or _text(call.get("status"))
    if status is None and kind == "end-of-call-report":
        status = "ended"
    if status is None:
        raise IntegrationError(f"{key}: payload has no call status")

    ended_reason = _text(message.get("endedReason")) or _text(call.get("endedReason"))
    started_at = _moment(message.get("startedAt")) or _moment(call.get("startedAt"))
    ended_at = _moment(message.get("endedAt")) or _moment(call.get("endedAt"))
    duration = _duration(message.get("durationSeconds"))
    if duration is None:
        duration = _duration(call.get("durationSeconds"))
    if duration is None:
        duration = _span(started_at, ended_at)
    cost = _money(message.get("cost"))
    if cost is None:
        cost = _money(call.get("cost"))

    artifact = message.get("artifact") if isinstance(message.get("artifact"), dict) else {}
    call_artifact = call.get("artifact") if isinstance(call.get("artifact"), dict) else {}
    recording_url = _text(artifact.get("recordingUrl")) or _text(call_artifact.get("recordingUrl"))
    analysis = message.get("analysis") if isinstance(message.get("analysis"), dict) else {}
    summary = _text(analysis.get("summary"))

    customer = message.get("customer") if isinstance(message.get("customer"), dict) else {}
    if not customer and isinstance(call.get("customer"), dict):
        customer = call["customer"]
    phone_number = message.get("phoneNumber") if isinstance(message.get("phoneNumber"), dict) else {}
    if not phone_number and isinstance(call.get("phoneNumber"), dict):
        phone_number = call["phoneNumber"]

    metadata = _mapping(call.get("metadata"))
    direction = _vapi_direction(_text(call.get("type")))
    disposition = _vapi_disposition(status, ended_reason, duration)
    event_type = "call.report" if kind == "end-of-call-report" else "call.status"
    event_key = _event_key("vapi", call_id, event_type, status, ended_reason or "")
    occurred_at = _occurred(
        key,
        [_epoch_millis(message.get("timestamp")), _utc(ended_at), _utc(started_at)],
        received_at,
    )
    lead_phone = normalize_phone(customer.get("number")) or _text(customer.get("number"))

    return {
        "provider": "vapi",
        "event_type": event_type,
        "event_key": event_key,
        "occurred_at": occurred_at,
        "call": {
            "id": call_id,
            "status": status.lower(),
            "disposition": disposition,
            "direction": direction,
            "from": lead_phone if direction == "inbound" else _text(phone_number.get("number")),
            "to": lead_phone if direction != "inbound" else _text(phone_number.get("number")),
            "started_at": started_at,
            "ended_at": ended_at,
            "duration_seconds": duration,
            "ended_reason": ended_reason,
            "recording_url": recording_url,
            "cost": cost,
            "summary": summary,
            "structured_outputs": _structured_outputs(artifact.get("structuredOutputs")),
            "metadata": metadata,
            "reference": _text(call.get("name")),
        },
        "lead": {
            "phone": lead_phone,
            "name": _text(customer.get("name")),
            "external_id": metadata.get("lead_id") or metadata.get("leadId"),
        },
        "crm": _crm(
            "vapi", call_id, event_type, disposition, occurred_at, duration,
            recording_url, event_key,
        ),
    }


def exotel_call_event(key: str, payload: dict, received_at: object = None) -> dict:
    """Map one Exotel voice ``StatusCallback`` onto a call event."""
    fields = {
        str(name).strip().lower(): value
        for name, value in payload.items()
        if isinstance(name, str) and name.strip()
    }
    call_id = _identifier(_field(fields, "callsid"))
    if call_id is None:
        raise IntegrationError(f"{key}: payload has no CallSid")
    status = (_text(_field(fields, "status")) or "").lower()
    event_type = "call.answered" if (_text(_field(fields, "eventtype")) or "").lower() == "answered" else "call.status"
    if not status:
        if event_type == "call.answered":
            status = "answered"
        else:
            raise IntegrationError(f"{key}: payload has no call status")

    direction = _exotel_direction(_text(_field(fields, "direction")))
    from_number = _text(_field(fields, "from"))
    to_number = _text(_field(fields, "to"))
    lead_phone = normalize_phone(from_number if direction == "inbound" else to_number)
    if lead_phone is None:
        lead_phone = from_number if direction == "inbound" else to_number

    started_at = _moment(_field(fields, "starttime"))
    ended_at = _moment(_field(fields, "endtime"))
    duration = _duration(_field(fields, "conversationduration"))
    if duration is None:
        duration = _duration(_field(fields, "duration"))
    if duration is None:
        duration = _span(started_at, ended_at)

    legs = _legs(_field(fields, "legs"))
    answered_by = _answered_by(legs)
    disposition = _exotel_disposition(status, event_type, duration, answered_by)
    custom_field = _text(_field(fields, "customfield"), limit=128)
    event_key = _event_key("exotel", call_id, event_type, status)
    occurred_at = _occurred(key, [_utc(ended_at), _utc(started_at)], received_at)
    recording_url = _text(_field(fields, "recordingurl"))
    if recording_url is not None and recording_url.lower() in {"null", "none"}:
        recording_url = None

    return {
        "provider": "exotel",
        "event_type": event_type,
        "event_key": event_key,
        "occurred_at": occurred_at,
        "call": {
            "id": call_id,
            "status": status,
            "disposition": disposition,
            "direction": direction,
            "from": from_number,
            "to": to_number,
            "started_at": started_at,
            "ended_at": ended_at,
            "duration_seconds": duration,
            "ended_reason": None,
            "recording_url": recording_url,
            "cost": None,
            "summary": None,
            "structured_outputs": {},
            "metadata": {"custom_field": custom_field} if custom_field else {},
            "reference": custom_field,
            "answered_by": answered_by,
            "legs": legs,
        },
        "lead": {
            "phone": lead_phone,
            "name": None,
            "external_id": custom_field,
        },
        "crm": _crm(
            "exotel", call_id, event_type, disposition, occurred_at, duration,
            recording_url, event_key,
        ),
    }


class CallEventMixin:
    """Turn one verified provider callback into the canonical call event.

    The concrete adapter sets ``provider`` (the webhook provider key),
    ``webhook_secret_env`` (the variable holding that provider's secret),
    ``event_action`` (the tool name) and ``display`` (its name in prose), and
    implements ``map_event`` with the provider's own mapper above.
    """

    provider: str = ""
    webhook_secret_env: str = ""
    event_action: str = ""
    display: str = ""

    @property
    def replay(self) -> ReplayGuard:
        """This adapter's replay guard, created on first use."""
        guard = self.__dict__.get("_replay_guard")
        if guard is None:
            guard = ReplayGuard()
            self.__dict__["_replay_guard"] = guard
        return guard

    def event_tool(self) -> dict:
        return tool(
            self.event_action,
            f"Verify one {self.display} call-status webhook delivery and map it "
            "onto the canonical call event: call status and disposition, the "
            "lead it belongs to, and the CRM activity to record.",
            {
                "body": {
                    "type": "string",
                    "description": "Exact raw request body as received. The "
                    "signature covers these bytes, so a re-serialized body will "
                    "not verify.",
                },
                "headers": {
                    "type": "object",
                    "description": "Request headers as a name-to-value object.",
                },
                "content_type": {
                    "type": "string",
                    "enum": ["json", "form"],
                    "description": "Body encoding, when it is not obvious from "
                    "the body itself.",
                },
                "received_at": {
                    "type": "string",
                    "description": "ISO 8601 arrival time. Defaults to the "
                    "payload's own timestamp, then to now (UTC).",
                },
            },
            ("body",),
        )

    def map_event(self, payload: dict, received_at: object) -> dict:
        raise NotImplementedError

    def call_event(self, action: str, params: dict) -> AdapterResult:
        raw = text(params, "body", self.key)
        headers = _headers(self.key, params.get("headers"))
        payload = parse_body(self.key, raw, params.get("content_type"))
        secret = self.secret(self.webhook_secret_env)
        raw_bytes = raw.encode("utf-8")
        if self.provider == "exotel" and _is_form(raw, params.get("content_type")):
            duplicate = _verify_exotel_form(
                self.key, headers, raw_bytes, secret, self.replay
            )
        else:
            duplicate = False
            try:
                verify_webhook(
                    self.provider, headers, raw_bytes, secret=secret, replay=self.replay
                )
            except WebhookRejected as error:
                if error.reason != "replayed":
                    raise IntegrationError(
                        f"{self.key}: webhook rejected ({error.reason})"
                    ) from None
                duplicate = True
        event = self.map_event(payload, params.get("received_at"))
        event["duplicate"] = duplicate
        return self.result(action, event["event_key"], event)


def _is_form(body: str, content_type: object) -> bool:
    """Whether a callback body is form-encoded rather than JSON."""
    kind = content_type.strip().lower() if isinstance(content_type, str) else ""
    if kind:
        return kind in _FORM_CONTENT_TYPES
    return not body.lstrip().startswith("{")


def _verify_exotel_form(
    key: str, headers: dict[str, str], raw: bytes, secret: str, replay: ReplayGuard
) -> bool:
    """Verify an Exotel form callback; True when the delivery was already seen.

    Exotel's voice callback is form-encoded by default, and the shared verifier
    in :mod:`app.integrations.webhook_security` parses JSON only. The checks are
    the ones it applies for Exotel: HMAC-SHA256 of the raw bytes carried on
    ``X-Exotel-Signature``, either as a bare hex digest or as
    ``v=<unix>,d=<hex>``; the signed timestamp window when the header carries
    one; and the replay guard keyed on the signature. Reason codes match the
    shared verifier so callers handle both the same way.
    """
    provided = ""
    for name, value in headers.items():
        if name.lower() == "x-exotel-signature":
            provided = value.strip()
            break
    if not provided:
        raise IntegrationError(f"{key}: webhook rejected (missing_signature)")
    timestamp: int | None = None
    digest = provided.lower()
    if digest.startswith("v="):
        parts: dict[str, str] = {}
        for part in provided.split(","):
            name, separator, value = part.partition("=")
            if separator:
                parts[name.strip().lower()] = value.strip()
        digest = parts.get("d", "").lower()
        if parts.get("v", "").isdigit():
            timestamp = int(parts["v"])
        if not digest:
            raise IntegrationError(f"{key}: webhook rejected (unsupported_signature)")
    expected = hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode(), digest.encode()):
        raise IntegrationError(f"{key}: webhook rejected (bad_signature)")
    if timestamp is not None:
        now = time.time()
        if now - timestamp > _FORM_TOLERANCE_SECONDS:
            raise IntegrationError(f"{key}: webhook rejected (stale_timestamp)")
        if timestamp - now > 60:
            raise IntegrationError(f"{key}: webhook rejected (future_timestamp)")
    if not replay.accept(f"exotel:{digest}"):
        return True
    return False


def _headers(key: str, value: object) -> dict[str, str]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise IntegrationError(f"{key}: headers must be an object")
    headers: dict[str, str] = {}
    for name, item in value.items():
        if not isinstance(name, str) or not name.strip():
            raise IntegrationError(f"{key}: headers must be named")
        if isinstance(item, bool) or not isinstance(item, (str, int, float)):
            raise IntegrationError(f"{key}: headers must map names to values")
        headers[name] = str(item)
    return headers


def _field(fields: dict[str, Any], name: str) -> object:
    return fields.get(name)


def _text(value: object, limit: int = 500) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        value = str(value)
    if not isinstance(value, str):
        return None
    text = re.sub(r"\s+", " ", value).strip()
    return text[:limit] or None


def _identifier(value: object) -> str | None:
    text = _text(value, limit=128)
    return text or None


def _number(value: object) -> float | None:
    """Read a number a form body delivers as text."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and re.fullmatch(r"-?\d+(?:\.\d+)?", value.strip()):
        return float(value.strip())
    return None


def _duration(value: object) -> int | None:
    number = _number(value)
    if number is None or number < 0:
        return None
    return int(round(number))


def _money(value: object) -> float | None:
    number = _number(value)
    if number is None or number < 0:
        return None
    return round(number, 4)


def _mapping(value: object, limit: int = 20) -> dict[str, str]:
    """Read a provider metadata object as a small string-to-string map."""
    if not isinstance(value, dict):
        return {}
    items: dict[str, str] = {}
    for name, item in value.items():
        if len(items) >= limit:
            break
        if not isinstance(name, str) or not name.strip():
            continue
        if isinstance(item, bool) or not isinstance(item, (str, int, float)):
            continue
        items[name.strip()[:64]] = str(item)[:256]
    return items


def _structured_outputs(value: object, limit: int = 20) -> dict[str, str]:
    """Read Vapi ``artifact.structuredOutputs`` as name-to-result."""
    if not isinstance(value, dict):
        return {}
    results: dict[str, str] = {}
    for entry in value.values():
        if len(results) >= limit:
            break
        if not isinstance(entry, dict):
            continue
        name = _text(entry.get("name"), limit=64)
        result = entry.get("result")
        if name is None or result is None or isinstance(result, (dict, list, bool)):
            continue
        results[name] = str(result)[:500]
    return results


def _legs(value: object, limit: int = 10) -> list[dict]:
    """Read Exotel ``Legs``, which arrive as a list or as a JSON string."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return []
    if not isinstance(value, list):
        return []
    legs: list[dict] = []
    for entry in value[:limit]:
        if not isinstance(entry, dict):
            continue
        legs.append(
            {
                "status": _text(entry.get("Status") or entry.get("status")),
                "duration_seconds": _duration(
                    entry.get("OnCallDuration", entry.get("on_call_duration"))
                ),
                "answered_by": _text(entry.get("AnsweredBy") or entry.get("answered_by")),
            }
        )
    return legs


def _answered_by(legs: list[dict]) -> str | None:
    for leg in legs:
        value = leg.get("answered_by")
        if value and value.upper() != "NA":
            return value
    return None


def _moment(value: object) -> str | None:
    """Keep a provider timestamp as ISO 8601, in UTC only when it states a zone."""
    if not isinstance(value, str):
        return None
    text = value.strip().replace(" ", "T")
    if not text:
        return None
    parsed = _utc(text)
    if parsed is None:
        return text if not _OFFSET.search(text) else None
    return parsed.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _utc(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    text = value.strip().replace(" ", "T")
    if not _OFFSET.search(text):
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


def _epoch_millis(value: object) -> datetime | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        return None
    seconds = value / 1000 if value > 100_000_000_000 else value
    try:
        return datetime.fromtimestamp(seconds, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def _span(started_at: str | None, ended_at: str | None) -> int | None:
    start, end = _utc(started_at), _utc(ended_at)
    if start is None or end is None or end < start:
        return None
    return int((end - start).total_seconds())


def _occurred(key: str, candidates: list[datetime | None], received_at: object) -> str:
    """The event time in UTC: an explicit arrival time, then the payload, then now."""
    if received_at is not None:
        stamp = _utc(received_at) if isinstance(received_at, str) else None
        if stamp is None:
            raise IntegrationError(
                f"{key}: received_at must be an ISO 8601 timestamp with a zone"
            )
        return stamp.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    for candidate in candidates:
        if candidate is not None:
            return candidate.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return (
        datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    )


def _event_key(*parts: str) -> str:
    material = "|".join(parts)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _vapi_direction(call_type: str | None) -> str:
    if call_type == "inboundPhoneCall":
        return "inbound"
    if call_type == "outboundPhoneCall":
        return "outbound"
    if call_type == "webCall":
        return "web"
    return "unknown"


def _vapi_disposition(status: str, ended_reason: str | None, duration: int | None) -> str:
    lowered = status.lower()
    if lowered in _VAPI_PENDING:
        return "in_progress"
    if lowered in _VAPI_LIVE:
        return "connected"
    if lowered != "ended":
        return "unknown"
    reason = (ended_reason or "").lower()
    if any(word in reason for word in _VAPI_NO_ANSWER):
        return "no_answer"
    if any(word in reason for word in _VAPI_BUSY):
        return "busy"
    if any(word in reason for word in _VAPI_VOICEMAIL):
        return "voicemail"
    if any(word in reason for word in _VAPI_FAILED):
        return "failed"
    if not reason:
        return "connected" if duration else "unknown"
    return "connected"


def _exotel_direction(direction: str | None) -> str:
    lowered = (direction or "").lower()
    if lowered == "inbound":
        return "inbound"
    if lowered in {"outbound-api", "outbound-dial"}:
        return "outbound"
    return "unknown"


def _exotel_disposition(
    status: str, event_type: str, duration: int | None, answered_by: str | None
) -> str:
    if event_type == "call.answered":
        return "connected"
    machine = (answered_by or "").lower() == "machine"
    if status in _EXOTEL_CONNECTED:
        if machine:
            return "voicemail"
        if duration is not None and duration <= 0:
            return "no_answer"
        return "connected"
    if status in _EXOTEL_BUSY:
        return "busy"
    if status in _EXOTEL_NO_ANSWER:
        return "no_answer"
    if status in _EXOTEL_FAILED:
        return "failed"
    return "unknown"


def _crm(
    provider: str,
    call_id: str,
    event_type: str,
    disposition: str,
    occurred_at: str,
    duration: int | None,
    recording_url: str | None,
    event_key: str,
) -> dict:
    return {
        "activity": "call",
        "outcome": disposition,
        "suggested_lead_status": SUGGESTED_LEAD_STATUS.get(disposition),
        "provider": provider,
        "call_id": call_id,
        "event_type": event_type,
        "occurred_at": occurred_at,
        "duration_seconds": duration,
        "recording_url": recording_url,
        "event_key": event_key,
    }
