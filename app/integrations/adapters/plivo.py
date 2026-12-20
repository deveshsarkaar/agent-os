"""Plivo Voice create-call API for a single destination."""

from urllib.parse import urlsplit

from ._calling import E164, accepted, account_segment, phone, text, tool
from .base import Adapter, AdapterResult, IntegrationError

_ACTION = "plivo_create_call"


class PlivoAdapter(Adapter):
    key = "plivo"
    department = "calling"
    auth = ("PLIVO_AUTH_ID", "PLIVO_AUTH_TOKEN")
    base_url = "https://api.plivo.com"

    def tools(self) -> list[dict]:
        return [
            tool(
                _ACTION,
                "Place a Plivo call to one number. Plivo fetches instructions from the answer URL.",
                {
                    "from_number": phone("Outbound caller ID in E.164."),
                    "to_number": phone("Destination phone number in E.164."),
                    "answer_url": {
                        "type": "string",
                        "format": "uri",
                        "description": "HTTPS URL serving Plivo XML.",
                    },
                },
                ("from_number", "to_number", "answer_url"),
            )
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        account = account_segment(self.key, self.secret("PLIVO_AUTH_ID"))
        answer_url = text(params, "answer_url", self.key)
        try:
            url = urlsplit(answer_url)
        except ValueError:
            raise IntegrationError(f"{self.key}: invalid answer_url") from None
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username is not None
            or url.fragment
        ):
            raise IntegrationError(
                f"{self.key}: answer_url must be an HTTPS URL without credentials or a fragment"
            )
        response = self.call(
            "POST",
            f"/v1/Account/{account}/Call/",
            auth=(account, self.secret("PLIVO_AUTH_TOKEN")),
            json={
                "from": text(params, "from_number", self.key, E164),
                "to": text(params, "to_number", self.key, E164),
                "answer_url": answer_url,
            },
        )
        return accepted(self, action, self.json(response), "request_uuid")


ADAPTER = PlivoAdapter()
