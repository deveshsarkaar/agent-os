"""Twilio SendGrid's v3 Mail Send API."""

from ._visit_messages import VisitInputError, email_content, parse_email, parse_visit
from .base import Adapter, AdapterResult, IntegrationError


class SendGridAdapter(Adapter):
    key = "sendgrid"
    department = "outreach"
    auth = ("SENDGRID_API_KEY",)
    base_url = "https://api.sendgrid.com"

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
            "name": "sendgrid_send_email",
            "description": "Submit one email from a verified sender using SendGrid.",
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
            "name": "sendgrid_send_visit_email",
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
        if action == "sendgrid_send_visit_email":
            return self._send_visit(action, params)
        for field in ("from_email", "to_email", "subject"):
            if not isinstance(params.get(field), str) or not params[field].strip():
                raise IntegrationError(f"sendgrid: {field} is required")
        content = []
        for field, mime in (("text", "text/plain"), ("html", "text/html")):
            if field in params:
                value = params[field]
                if not isinstance(value, str) or not value.strip():
                    raise IntegrationError(f"sendgrid: {field} must be nonempty")
                content.append({"type": mime, "value": value})
        if not content:
            raise IntegrationError("sendgrid: provide text or html")
        payload = {
            "personalizations": [{"to": [{"email": params["to_email"]}]}],
            "from": {"email": params["from_email"]},
            "subject": params["subject"],
            "content": content,
        }
        return self._submit(action, payload)

    def _send_visit(self, action: str, params: dict) -> AdapterResult:
        try:
            visit = parse_visit(params)
            sender = parse_email(params, "from_email")
            recipient = parse_email(params, "to_email")
        except VisitInputError as error:
            raise IntegrationError(f"sendgrid: {error}") from None
        subject, text, html = email_content(str(params["kind"]), visit)
        payload = {
            "personalizations": [{"to": [{"email": recipient}]}],
            "from": {"email": sender},
            "subject": subject,
            "content": [{"type": "text/plain", "value": text},
                        {"type": "text/html", "value": html}],
        }
        return self._submit(action, payload)

    def _submit(self, action: str, payload: dict) -> AdapterResult:
        response = self.call("POST", "/v3/mail/send", json=payload,
                             headers={"Authorization": f"Bearer {self.secret(self.auth[0])}"})
        if response.status_code != 202:
            raise IntegrationError(f"sendgrid: unexpected HTTP {response.status_code}")
        reference = response.headers.get("X-Message-ID", "").strip()
        if not reference:
            raise IntegrationError("sendgrid: HTTP 202 accepted without a message ID; do not resend automatically")
        return self.result(action, reference, {"status_code": 202, "x-message-id": reference})


ADAPTER = SendGridAdapter()
