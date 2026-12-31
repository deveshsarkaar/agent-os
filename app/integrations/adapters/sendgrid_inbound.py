"""Twilio SendGrid Inbound Parse: verify and normalize one inbound email.

Provider notes, from SendGrid's Inbound Parse documentation:

* SendGrid receives mail for the configured hostname, parses it and POSTs the
  parts to the destination URL as ``multipart/form-data``: ``headers``, ``to``,
  ``from``, ``subject``, ``text``, ``html``, ``envelope`` (JSON), ``charsets``
  (JSON), ``attachment-info`` (JSON keyed ``attachment1``..) and the attachment
  parts themselves.
* SendGrid signs nothing, so the destination URL is the only credential: the
  host puts a shared token in it and rejects a delivery that does not present
  it. This adapter compares that token in constant time.
* Parsing happens locally. The adapter sends no request, so a delivery cannot be
  replayed against the provider and no attachment URL is fetched from here.
"""

from __future__ import annotations

import hmac
import re

from .base import Adapter, AdapterResult, IntegrationError

_EMAIL = re.compile(r"[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,24}")
_MAX_ATTACHMENTS = 50


def _email(provider: str, value: object, name: str, required: bool) -> str | None:
    if value is None or value == "":
        if required:
            raise IntegrationError(f"{provider}: {name} is required")
        return None
    if not isinstance(value, str) or not _EMAIL.fullmatch(value.strip().lower()):
        raise IntegrationError(f"{provider}: invalid {name}")
    return value.strip().lower()


def _text(provider: str, value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise IntegrationError(f"{provider}: {name} must be a string")
    return value


def _mapping(provider: str, value: object, name: str) -> dict:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise IntegrationError(f"{provider}: {name} must be an object")
    return value


def _addresses(provider: str, value: object) -> list[str]:
    """Split SendGrid's comma-joined recipient header into usable addresses."""
    if value is None or value == "":
        return []
    if not isinstance(value, str):
        raise IntegrationError(f"{provider}: invalid to")
    found = []
    for part in value.split(","):
        candidate = part.strip().strip('"')
        if "<" in candidate and ">" in candidate:
            candidate = candidate[candidate.index("<") + 1:candidate.rindex(">")]
        candidate = candidate.strip().lower()
        if _EMAIL.fullmatch(candidate):
            found.append(candidate)
    return found


class SendGridInboundAdapter(Adapter):
    key = "sendgrid_inbound"
    department = "outreach"
    auth = ("SENDGRID_INBOUND_PARSE_TOKEN",)
    base_url = "https://api.sendgrid.com"

    def tools(self) -> list[dict]:
        return [{
            "name": "sendgrid_inbound_parse",
            "description": (
                "Verify a SendGrid Inbound Parse delivery's shared token and "
                "normalize the parsed email: sender, recipients, subject, text, "
                "html and attachment metadata. Parses locally; sends no request."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "token": {
                        "type": "string",
                        "description": "Shared token the destination URL carries; compared with the configured secret.",
                    },
                    "from_email": {
                        "type": "string",
                        "format": "email",
                        "description": "The delivery's 'from' field.",
                    },
                    "to": {
                        "type": "string",
                        "description": "The delivery's comma-joined 'to' field.",
                    },
                    "subject": {"type": "string"},
                    "text": {"type": "string", "description": "Plain-text body SendGrid parsed."},
                    "html": {"type": "string", "description": "HTML body SendGrid parsed."},
                    "envelope": {
                        "type": "object",
                        "description": "Parsed 'envelope' JSON: {\"from\": address, \"to\": [addresses]}.",
                    },
                    "attachment_info": {
                        "type": "object",
                        "description": "Parsed 'attachment-info' JSON, keyed attachment1.. with filename, type and size.",
                    },
                },
                "required": ["token"],
                "additionalProperties": False,
            },
        }]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        expected = self.secret(self.auth[0])
        presented = params.get("token")
        if not isinstance(presented, str) or not hmac.compare_digest(presented, expected):
            raise IntegrationError(f"{self.key}: invalid webhook token")
        sender = _email(self.key, params.get("from_email"), "from_email", required=False)
        recipients = _addresses(self.key, params.get("to"))
        envelope = _mapping(self.key, params.get("envelope"), "envelope")
        envelope_from = _email(self.key, envelope.get("from"), "envelope.from", required=False)
        envelope_to = envelope.get("to")
        if envelope_to is not None and not isinstance(envelope_to, list):
            raise IntegrationError(f"{self.key}: invalid envelope.to")
        attachments = []
        info = _mapping(self.key, params.get("attachment_info"), "attachment_info")
        if len(info) > _MAX_ATTACHMENTS:
            raise IntegrationError(f"{self.key}: too many attachments")
        for field, meta in info.items():
            if not isinstance(field, str) or not field.startswith("attachment"):
                raise IntegrationError(f"{self.key}: invalid attachment field")
            meta = _mapping(self.key, meta, "attachment_info")
            size = meta.get("size")
            attachments.append({
                "field": field,
                "filename": meta.get("filename") if isinstance(meta.get("filename"), str) else None,
                "type": meta.get("type") if isinstance(meta.get("type"), str) else None,
                "size": size if type(size) is int and size >= 0 else None,
            })
        subject = _text(self.key, params.get("subject"), "subject")
        text = _text(self.key, params.get("text"), "text")
        html = _text(self.key, params.get("html"), "html")
        lead = {
            "from": sender or envelope_from,
            "to": recipients or [item for item in (envelope_to or []) if isinstance(item, str)],
            "subject": subject,
            "text": text,
            "html": html,
            "has_text": bool(text),
            "has_html": bool(html),
            "attachments": attachments,
        }
        return self.result(action, "", lead)


ADAPTER = SendGridInboundAdapter()
