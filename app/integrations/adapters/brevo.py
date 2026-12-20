"""Brevo's transactional email API."""

from .base import Adapter, AdapterResult, IntegrationError


class BrevoAdapter(Adapter):
    key = "brevo"
    department = "outreach"
    auth = ("BREVO_API_KEY",)
    base_url = "https://api.brevo.com"

    def tools(self) -> list[dict]:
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
        }]

    def _execute(self, action: str, params: dict) -> AdapterResult:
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
        response = self.call("POST", "/v3/smtp/email", headers={"api-key": self.secret(self.auth[0])}, json=payload)
        raw = self.json(response)
        reference = raw.get("messageId")
        if not isinstance(reference, str) or not reference.strip():
            raise IntegrationError("brevo: response lacks a message ID")
        return self.result(action, reference, raw)


ADAPTER = BrevoAdapter()
