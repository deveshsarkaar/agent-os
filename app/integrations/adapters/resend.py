"""Resend's transactional email API."""

import re

from ._visit_messages import VISIT_KINDS, VisitInputError, email_content, parse_visit
from .base import Adapter, AdapterResult, IntegrationError

_EMAIL = re.compile(r"^[^@\s,;<>]{1,64}@[^@\s,;<>]{1,190}\.[A-Za-z]{2,}$")


class ResendAdapter(Adapter):
    key = "resend"
    department = "outreach"
    auth = ("RESEND_API_KEY",)
    base_url = "https://api.resend.com"

    def tools(self) -> list[dict]:
        visit_properties = {
            "kind": {"type": "string", "enum": list(VISIT_KINDS),
                     "description": "Which lifecycle message to send."},
            "lead_name": {"type": "string", "minLength": 1, "maxLength": 120},
            "property_name": {"type": "string", "minLength": 1, "maxLength": 160},
            "starts_at": {"type": "string", "minLength": 1,
                          "description": "Visit start as an ISO 8601 timestamp with a UTC offset."},
            "agent_name": {"type": "string", "minLength": 1, "maxLength": 120},
            "reschedule_url": {"type": "string", "minLength": 1, "maxLength": 2048},
        }
        return [{
            "name": "resend_send_email",
            "description": "Send one email from a verified sender using Resend.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "from_email": {"type": "string", "format": "email"},
                    "to_email": {"type": "string", "format": "email"},
                    "subject": {"type": "string", "minLength": 1},
                    "text": {"type": "string", "minLength": 1},
                    "html": {"type": "string", "minLength": 1},
                },
                "required": ["from_email", "to_email", "subject"],
                "anyOf": [{"required": ["text"]}, {"required": ["html"]}],
                "additionalProperties": False,
            },
        }, {
            "name": "resend_send_visit_email",
            "description": (
                "Send the site-visit email for a booked, upcoming or missed visit. The subject, "
                "plain text and HTML are built from the same content the WhatsApp templates use."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "from_email": {"type": "string", "format": "email"},
                    "to_email": {"type": "string", "format": "email"},
                    **visit_properties,
                },
                "required": ["from_email", "to_email", "kind", "lead_name", "property_name",
                             "starts_at", "agent_name", "reschedule_url"],
                "additionalProperties": False,
            },
        }]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        if action == "resend_send_visit_email":
            return self._send_visit(action, params)
        for field in ("from_email", "to_email", "subject"):
            if not isinstance(params.get(field), str) or not params[field].strip():
                raise IntegrationError(f"resend: {field} is required")
        payload = {"from": params["from_email"], "to": [params["to_email"]], "subject": params["subject"]}
        content = {field: params[field] for field in ("text", "html") if field in params}
        if not content or any(not isinstance(value, str) or not value.strip() for value in content.values()):
            raise IntegrationError("resend: provide nonempty text or html")
        payload.update(content)
        return self._send(action, payload)

    def _send_visit(self, action: str, params: dict) -> AdapterResult:
        try:
            visit = parse_visit(params)
        except VisitInputError as error:
            raise IntegrationError(f"resend: {error}") from None
        sender, recipient = params.get("from_email"), params.get("to_email")
        for field, value in (("from_email", sender), ("to_email", recipient)):
            if not isinstance(value, str) or not _EMAIL.fullmatch(value.strip()):
                raise IntegrationError(f"resend: {field} must be a single email address")
        subject, text, html = email_content(str(params["kind"]), visit)
        return self._send(action, {"from": sender.strip(), "to": [recipient.strip()],
                                   "subject": subject, "text": text, "html": html})

    def _send(self, action: str, payload: dict) -> AdapterResult:
        response = self.call("POST", "/emails", headers={"Authorization": f"Bearer {self.secret(self.auth[0])}"},
                             json=payload)
        raw = self.json(response)
        reference = raw.get("id")
        if not isinstance(reference, str) or not reference.strip():
            raise IntegrationError("resend: response lacks a message ID")
        return self.result(action, reference, raw)


ADAPTER = ResendAdapter()
