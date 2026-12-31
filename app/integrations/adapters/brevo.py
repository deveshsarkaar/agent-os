"""Brevo's transactional email API."""

from ._visit_messages import VisitInputError, email_content, parse_email, parse_visit
from .base import Adapter, AdapterResult, IntegrationError


class BrevoAdapter(Adapter):
    key = "brevo"
    department = "outreach"
    auth = ("BREVO_API_KEY",)
    base_url = "https://api.brevo.com"

    def tools(self) -> list[dict]:
        visit_properties = {
            "kind": {"type": "string", "enum": ["confirmation", "reminder", "no_show_recovery"],
                     "description": "Which lifecycle message to send."},
            "lead_name": {"type": "string", "minLength": 1, "maxLength": 120},
            "property_name": {"type": "string", "minLength": 1, "maxLength": 160},
            "starts_at": {"type": "string", "minLength": 1,
                          "description": "Visit start as an ISO 8601 timestamp with a UTC offset."},
            "agent_name": {"type": "string", "minLength": 1, "maxLength": 120},
            "reschedule_url": {"type": "string", "minLength": 1, "maxLength": 2048},
        }
        return [{
            "name": "brevo_send_email",
            "description": "Send one transactional email from a verified sender using Brevo.",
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
            "name": "brevo_send_visit_email",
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
        if action == "brevo_send_visit_email":
            return self._send_visit(action, params)
        for field in ("from_email", "to_email", "subject"):
            if not isinstance(params.get(field), str) or not params[field].strip():
                raise IntegrationError(f"brevo: {field} is required")
        payload = {
            "sender": {"email": params["from_email"]},
            "to": [{"email": params["to_email"]}],
            "subject": params["subject"],
        }
        content = {remote: params[local] for local, remote in (("text", "textContent"), ("html", "htmlContent"))
                   if local in params}
        if not content or any(not isinstance(value, str) or not value.strip() for value in content.values()):
            raise IntegrationError("brevo: provide nonempty text or html")
        payload.update(content)
        return self._submit(action, payload)

    def _send_visit(self, action: str, params: dict) -> AdapterResult:
        try:
            visit = parse_visit(params)
            sender = parse_email(params, "from_email")
            recipient = parse_email(params, "to_email")
        except VisitInputError as error:
            raise IntegrationError(f"brevo: {error}") from None
        subject, text, html = email_content(str(params["kind"]), visit)
        return self._submit(action, {
            "sender": {"email": sender},
            "to": [{"email": recipient}],
            "subject": subject,
            "textContent": text,
            "htmlContent": html,
        })

    def _submit(self, action: str, payload: dict) -> AdapterResult:
        response = self.call("POST", "/v3/smtp/email",
                             headers={"api-key": self.secret(self.auth[0])}, json=payload)
        raw = self.json(response)
        reference = raw.get("messageId")
        if not isinstance(reference, str) or not reference.strip():
            raise IntegrationError("brevo: response lacks a message ID")
        return self.result(action, reference, raw)


ADAPTER = BrevoAdapter()
