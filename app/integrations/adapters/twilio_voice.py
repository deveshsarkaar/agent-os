"""Twilio Calls API with inline TwiML."""

from xml.etree.ElementTree import Element, SubElement, tostring

from ._calling import E164, accepted, account_segment, phone, text, tool
from .base import Adapter, AdapterResult

_ACTION = "twilio_voice_create_call"


class TwilioVoiceAdapter(Adapter):
    key = "twilio_voice"
    department = "calling"
    auth = ("TWILIO_ACCOUNT_SID", "TWILIO_API_KEY_SID", "TWILIO_API_KEY_SECRET")
    base_url = "https://api.twilio.com"

    def tools(self) -> list[dict]:
        return [
            tool(
                _ACTION,
                "Place a Twilio call and read a message aloud using TwiML Say.",
                {
                    "from_number": phone(
                        "Twilio number or verified outgoing caller ID in E.164."
                    ),
                    "to_number": phone("Destination phone number in E.164."),
                    "message": {
                        "type": "string",
                        "minLength": 1,
                        "description": "Text to read aloud.",
                    },
                },
                ("from_number", "to_number", "message"),
            )
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        account = account_segment(self.key, self.secret("TWILIO_ACCOUNT_SID"))
        message = text(params, "message", self.key)
        twiml = Element("Response")
        SubElement(twiml, "Say").text = message
        response = self.call(
            "POST",
            f"/2010-04-01/Accounts/{account}/Calls.json",
            auth=(
                self.secret("TWILIO_API_KEY_SID"),
                self.secret("TWILIO_API_KEY_SECRET"),
            ),
            data={
                "From": text(params, "from_number", self.key, E164),
                "To": text(params, "to_number", self.key, E164),
                "Twiml": tostring(twiml, encoding="unicode"),
            },
        )
        return accepted(self, action, self.json(response), "sid")


ADAPTER = TwilioVoiceAdapter()
