"""Find and verify professional email addresses with Hunter API v2."""
from .base import Adapter, AdapterResult, IntegrationError


class HunterAdapter(Adapter):
    key = "hunter"
    department = "lead_research"
    auth = ("HUNTER_API_KEY",)
    base_url = "https://api.hunter.io"

    def tools(self) -> list[dict]:
        text = {"type": "string", "minLength": 1}
        return [
            {
                "name": "hunter_email_finder",
                "description": "Find a professional email using first name, last name, and company domain.",
                "input_schema": {
                    "type": "object", "additionalProperties": False,
                    "properties": {"domain": text, "first_name": text, "last_name": text},
                    "required": ["domain", "first_name", "last_name"],
                },
            },
            {
                "name": "hunter_email_verifier",
                "description": "Check deliverability without sending an email. See the provider's returned status.",
                "input_schema": {
                    "type": "object", "additionalProperties": False,
                    "properties": {"email": {**text, "format": "email"}}, "required": ["email"],
                },
            },
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        finder = action == "hunter_email_finder"
        endpoint = "/v2/email-finder" if finder else "/v2/email-verifier"
        fields = ("domain", "first_name", "last_name") if finder else ("email",)
        query = {}
        for name in fields:
            value = params[name]
            if not isinstance(value, str) or not value.strip():
                raise IntegrationError(f"hunter: {name} must not be empty")
            query[name] = value.strip()
        if not finder:
            email = query["email"]
            local, _, domain = email.partition("@")
            if not local or not domain or "@" in domain or any(char.isspace() for char in email):
                raise IntegrationError("hunter: invalid email")
        response = self.call("GET", endpoint, params=query, headers={"X-API-KEY": self.secret("HUNTER_API_KEY")})
        if not finder and response.status_code == 202:
            raise IntegrationError("hunter: HTTP 202 verification pending")
        payload = self.json(response)
        data = payload.get("data")
        if (
            not isinstance(data, dict) or payload.get("errors") or "email" not in data
            or (data["email"] is not None and (not isinstance(data["email"], str) or not data["email"]))
            or (not finder and (not data["email"] or not isinstance(data.get("status"), str) or not data["status"]))
        ):
            raise IntegrationError("hunter: invalid email lookup response")
        # Hunter returns contact data, but no API request/record ID for these operations.
        return self.result(action, None, payload)


ADAPTER = HunterAdapter()
