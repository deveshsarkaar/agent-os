"""Knowlarity SuperReceptionist outbound Click-to-Call."""

from ._calling import E164, accepted, phone, text, tool
from .base import Adapter, AdapterResult, IntegrationError

_ACTION = "knowlarity_make_call"
_COUNTRY = r"^[A-Z]{2}$"


class KnowlarityAdapter(Adapter):
    key = "knowlarity"
    department = "calling"
    auth = ("KNOWLARITY_SR_API_KEY", "KNOWLARITY_APPLICATION_ACCESS_KEY")
    base_url = "https://kpi.knowlarity.com"

    def tools(self) -> list[dict]:
        return [
            tool(
                _ACTION,
                "Place a Knowlarity click-to-call between an agent and a customer.",
                {
                    "k_number": phone(
                        "SuperReceptionist number allocated to this account."
                    ),
                    "agent_number": phone("Agent's number in E.164."),
                    "customer_number": phone("Customer's number in E.164."),
                    "caller_id": phone("Display number for both parties in E.164."),
                    "country_code": {
                        "type": "string",
                        "pattern": _COUNTRY,
                        "description": "Agent's country, e.g. IN.",
                    },
                },
                (
                    "k_number",
                    "agent_number",
                    "customer_number",
                    "caller_id",
                    "country_code",
                ),
            )
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        payload = {
            name: text(params, name, self.key, E164)
            for name in ("k_number", "agent_number", "customer_number", "caller_id")
        }
        payload["country_code"] = text(params, "country_code", self.key, _COUNTRY)
        response = self.call(
            "POST",
            "/Basic/v1/account/call/makecall",
            headers={
                "Accept": "application/json",
                "Authorization": self.secret("KNOWLARITY_SR_API_KEY"),
                "X-API-Key": self.secret("KNOWLARITY_APPLICATION_ACCESS_KEY"),
            },
            json=payload,
        )
        raw = self.json(response)
        success = raw.get("success")
        if not isinstance(success, dict) or success.get("status") != "success":
            raise IntegrationError(f"{self.key}: call was not accepted")
        return accepted(self, action, raw, "success", "call_id")


ADAPTER = KnowlarityAdapter()
