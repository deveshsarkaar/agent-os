"""Exotel Voice v1 two-number outbound connection."""

from ._calling import E164, accepted, account_segment, phone, text, tool
from .base import Adapter, AdapterResult, IntegrationError

_ACTION = "exotel_connect_call"
_HOSTS = {"singapore": "https://api.exotel.com", "mumbai": "https://api.in.exotel.com"}


class ExotelAdapter(Adapter):
    key = "exotel"
    department = "calling"
    auth = ("EXOTEL_ACCOUNT_SID", "EXOTEL_API_KEY", "EXOTEL_API_TOKEN", "EXOTEL_REGION")
    base_url = _HOSTS["singapore"]

    def tools(self) -> list[dict]:
        return [
            tool(
                _ACTION,
                "Call an agent's number first, then dial and connect the customer's number.",
                {
                    "from_number": phone("Agent's number to dial first, in E.164."),
                    "to_number": phone("Customer's number in E.164."),
                    "caller_id": {
                        "type": "string",
                        "minLength": 1,
                        "description": "ExoPhone virtual number.",
                    },
                },
                ("from_number", "to_number", "caller_id"),
            )
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        region = self.secret("EXOTEL_REGION").strip().lower()
        if region not in _HOSTS:
            raise IntegrationError(
                f"{self.key}: EXOTEL_REGION must be singapore or mumbai"
            )
        account = account_segment(self.key, self.secret("EXOTEL_ACCOUNT_SID"))
        response = self.call(
            "POST",
            f"/v1/Accounts/{account}/Calls/connect",
            base_url=_HOSTS[region],
            auth=(self.secret("EXOTEL_API_KEY"), self.secret("EXOTEL_API_TOKEN")),
            headers={"Accept": "application/json"},
            data={
                "From": text(params, "from_number", self.key, E164),
                "To": text(params, "to_number", self.key, E164),
                "CallerId": text(params, "caller_id", self.key),
            },
        )
        return accepted(self, action, self.json(response), "Call", "Sid")


ADAPTER = ExotelAdapter()
