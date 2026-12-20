"""Twilio SendGrid's v3 Mail Send API."""

from .base import Adapter, AdapterResult, IntegrationError


class SendGridAdapter(Adapter):
    key = "sendgrid"
    department = "outreach"
    auth = ("SENDGRID_API_KEY",)
    base_url = "https://api.sendgrid.com"

    def tools(self) -> list[dict]:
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
        }]

    def _execute(self, action: str, params: dict) -> AdapterResult:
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
        response = self.call("POST", "/v3/mail/send", json=payload,
                             headers={"Authorization": f"Bearer {self.secret(self.auth[0])}"})
        if response.status_code != 202:
            raise IntegrationError(f"sendgrid: unexpected HTTP {response.status_code}")
        reference = response.headers.get("X-Message-ID", "").strip()
        if not reference:
            raise IntegrationError("sendgrid: HTTP 202 accepted without a message ID; do not resend automatically")
        return self.result(action, reference, {"status_code": 202, "x-message-id": reference})


ADAPTER = SendGridAdapter()
