"""Resend's transactional email API."""

from .base import Adapter, AdapterResult, IntegrationError


class ResendAdapter(Adapter):
    key = "resend"
    department = "outreach"
    auth = ("RESEND_API_KEY",)
    base_url = "https://api.resend.com"

    def tools(self) -> list[dict]:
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
        }]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        for field in ("from_email", "to_email", "subject"):
            if not isinstance(params.get(field), str) or not params[field].strip():
                raise IntegrationError(f"resend: {field} is required")
        payload = {"from": params["from_email"], "to": [params["to_email"]], "subject": params["subject"]}
        content = {field: params[field] for field in ("text", "html") if field in params}
        if not content or any(not isinstance(value, str) or not value.strip() for value in content.values()):
            raise IntegrationError("resend: provide nonempty text or html")
        payload.update(content)
        response = self.call("POST", "/emails", headers={"Authorization": f"Bearer {self.secret(self.auth[0])}"},
                             json=payload)
        raw = self.json(response)
        reference = raw.get("id")
        if not isinstance(reference, str) or not reference.strip():
            raise IntegrationError("resend: response lacks a message ID")
        return self.result(action, reference, raw)


ADAPTER = ResendAdapter()
