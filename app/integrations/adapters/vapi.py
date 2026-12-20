"""Vapi outbound calls using a saved assistant and phone number."""

from ._calling import E164, accepted, phone, text, tool
from .base import Adapter, AdapterResult

_ACTION = "vapi_create_call"


class VapiAdapter(Adapter):
    key = "vapi"
    department = "calling"
    auth = ("VAPI_API_KEY",)
    base_url = "https://api.vapi.ai"

    def tools(self) -> list[dict]:
        return [
            tool(
                _ACTION,
                "Place a Vapi call using a saved Vapi assistant and Vapi phone-number ID.",
                {
                    "assistant_id": {
                        "type": "string",
                        "minLength": 1,
                        "description": "Saved assistant ID.",
                    },
                    "phone_number_id": {
                        "type": "string",
                        "minLength": 1,
                        "description": "Vapi phone-number ID.",
                    },
                    "to_number": phone("Customer's number in E.164."),
                },
                ("assistant_id", "phone_number_id", "to_number"),
            )
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        response = self.call(
            "POST",
            "/call",
            headers={"Authorization": f"Bearer {self.secret('VAPI_API_KEY')}"},
            json={
                "assistantId": text(params, "assistant_id", self.key),
                "phoneNumberId": text(params, "phone_number_id", self.key),
                "customer": {"number": text(params, "to_number", self.key, E164)},
            },
        )
        return accepted(self, action, self.json(response), "id")


ADAPTER = VapiAdapter()
