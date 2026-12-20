"""Retell v2 outbound phone call creation."""

from ._calling import E164, accepted, phone, text, tool
from .base import Adapter, AdapterResult

_ACTION = "retell_create_phone_call"


class RetellAdapter(Adapter):
    key = "retell"
    department = "calling"
    auth = ("RETELL_API_KEY",)
    base_url = "https://api.retellai.com"

    def tools(self) -> list[dict]:
        return [
            tool(
                _ACTION,
                "Place a Retell call using the agent bound to the caller's number, or an override agent.",
                {
                    "from_number": phone(
                        "Retell-managed outbound phone number in E.164."
                    ),
                    "to_number": phone("Customer's number in E.164."),
                    "override_agent_id": {
                        "type": "string",
                        "minLength": 1,
                        "description": "Optional agent ID.",
                    },
                },
                ("from_number", "to_number"),
            )
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        payload = {
            "from_number": text(params, "from_number", self.key, E164),
            "to_number": text(params, "to_number", self.key, E164),
        }
        if "override_agent_id" in params:
            payload["override_agent_id"] = text(params, "override_agent_id", self.key)
        response = self.call(
            "POST",
            "/v2/create-phone-call",
            headers={"Authorization": f"Bearer {self.secret('RETELL_API_KEY')}"},
            json=payload,
        )
        return accepted(self, action, self.json(response), "call_id")


ADAPTER = RetellAdapter()
