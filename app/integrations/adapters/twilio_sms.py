"""Twilio Programmable Messaging: send one SMS, read one message's status.

Provider notes, from Twilio's Messages resource documentation:

* Create is ``POST /2010-04-01/Accounts/{AccountSid}/Messages.json`` with
  ``To``, ``Body`` and either ``From`` or ``MessagingServiceSid``; a created
  message answers ``201`` with its ``sid`` and ``status``.
* Fetch is ``GET /2010-04-01/Accounts/{AccountSid}/Messages/{MessageSid}.json``.
* API keys authenticate with HTTP basic auth: the key SID is the user and the
  key secret is the password. The account SID fills the path, never the body.
* SMS is billed per segment and Twilio has no idempotency key, so a send is
  attempted exactly once. The base transport only retries a call that carries
  an idempotency key, which this adapter never sets on a send.
"""

from ._calling import E164, account_segment, phone, text, tool
from .base import Adapter, AdapterResult, IntegrationError

_SEND = "twilio_sms_send_message"
_GET = "twilio_sms_get_message"
_MAX_BODY = 1600
_SID = r"[A-Za-z0-9]{1,64}"


class TwilioSmsAdapter(Adapter):
    key = "twilio_sms"
    department = "outreach"
    auth = ("TWILIO_ACCOUNT_SID", "TWILIO_API_KEY_SID", "TWILIO_API_KEY_SECRET")
    base_url = "https://api.twilio.com"

    def tools(self) -> list[dict]:
        return [
            tool(
                _SEND,
                "Send one SMS through Twilio from a number or messaging service.",
                {
                    "to_number": phone("Destination phone number in E.164."),
                    "body": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": _MAX_BODY,
                        "description": "Message text. Long bodies are billed per segment.",
                    },
                    "from_number": phone(
                        "Twilio number or verified sender in E.164, when not using a messaging service."
                    ),
                    "messaging_service_sid": {
                        "type": "string",
                        "pattern": f"^{_SID}$",
                        "description": "Messaging Service SID (MG...) instead of a from number.",
                    },
                },
                ("to_number", "body"),
            ),
            tool(
                _GET,
                "Read one Twilio message: status, segments, price and error code.",
                {
                    "message_sid": {
                        "type": "string",
                        "pattern": f"^{_SID}$",
                        "description": "Message SID (SM...) returned when it was created.",
                    },
                },
                ("message_sid",),
            ),
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        account = account_segment(self.key, self.secret("TWILIO_ACCOUNT_SID"))
        credentials = (
            self.secret("TWILIO_API_KEY_SID"),
            self.secret("TWILIO_API_KEY_SECRET"),
        )
        root = f"/2010-04-01/Accounts/{account}"
        if action == _GET:
            sid = text(params, "message_sid", self.key, _SID)
            payload = self.json(self.call("GET", f"{root}/Messages/{sid}.json", auth=credentials))
            reference = payload.get("sid")
            if not isinstance(reference, str) or not reference:
                raise IntegrationError(f"{self.key}: response missing message SID")
            return self.result(action, reference, payload)
        sender = text(params, "from_number", self.key, E164) if params.get("from_number") else None
        service = (
            text(params, "messaging_service_sid", self.key, _SID)
            if params.get("messaging_service_sid")
            else None
        )
        if sender is None and service is None:
            raise IntegrationError(
                f"{self.key}: provide from_number or messaging_service_sid"
            )
        if sender is not None and service is not None:
            raise IntegrationError(
                f"{self.key}: provide either from_number or messaging_service_sid, not both"
            )
        body = text(params, "body", self.key)
        if len(body) > _MAX_BODY:
            raise IntegrationError(f"{self.key}: body must be at most {_MAX_BODY} characters")
        form = {"To": text(params, "to_number", self.key, E164), "Body": body}
        form["From" if sender is not None else "MessagingServiceSid"] = sender or service
        response = self.call("POST", f"{root}/Messages.json", auth=credentials, data=form)
        if response.status_code != 201:
            raise IntegrationError(f"{self.key}: unexpected HTTP {response.status_code}")
        payload = self.json(response)
        reference = payload.get("sid")
        if not isinstance(reference, str) or not reference:
            raise IntegrationError(
                f"{self.key}: accepted without a message SID; do not resend automatically"
            )
        return self.result(action, reference, payload)


ADAPTER = TwilioSmsAdapter()
