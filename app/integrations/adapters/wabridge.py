"""Wrap the existing WA Bridge connector with the integration HTTP client."""

import re

import httpx

from app.connectors.base import ChannelError, OutboundMessage
from app.connectors.whatsapp import WABRIDGE, WhatsAppTransport

from ._visit_messages import VISIT_KINDS, VisitInputError, parse_visit, whatsapp_body_parameters
from .base import Adapter, AdapterResult, IntegrationError

# One approved WA Bridge template per visit lifecycle message.
VISIT_TEMPLATE_ENV = {
    "confirmation": "WABRIDGE_VISIT_TEMPLATE_CONFIRMATION",
    "reminder": "WABRIDGE_VISIT_TEMPLATE_REMINDER",
    "no_show_recovery": "WABRIDGE_VISIT_TEMPLATE_NO_SHOW_RECOVERY",
}


class _BridgeClient:
    def __init__(self, adapter: Adapter) -> None:
        self.adapter = adapter
        self.raw: dict | None = None
        self.error: IntegrationError | None = None

    def post(self, url: str, *, json: dict, timeout: float) -> httpx.Response:
        # Delegate payload construction to the connector. Reject fallback to a
        # different transport and use the shared client's <=15s timeout.
        if url != WABRIDGE:
            raise IntegrationError("wabridge: unexpected connector endpoint")
        path = url.removeprefix(self.adapter.base_url)
        try:
            response = self.adapter.call("POST", path, json=json)
            self.raw = self.adapter.json(response)
            info = self.raw.get("data")
            if info is not None and not isinstance(info, dict):
                raise IntegrationError("wabridge: expected a message data object")
        except IntegrationError as exc:
            # The connector wraps the exception in ChannelError. Preserve the
            # already sanitized shared HTTP error instead of exposing its text.
            self.error = exc
            raise
        return response


class WABridgeAdapter(Adapter):
    key = "wabridge"
    department = "outreach"
    # Explicit template required: the legacy connector's fallback is an
    # account-specific approved template, not suitable as an adapter default.
    auth = ("WABRIDGE_APP_KEY", "WABRIDGE_AUTH_KEY", "WABRIDGE_DEVICE_ID", "WABRIDGE_TEMPLATE_ID")
    base_url = "https://web.wabridge.com"

    def tools(self) -> list[dict]:
        return [{
            "name": "wabridge_send_text",
            "description": "Send WhatsApp text using the configured WA Bridge device and approved template.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "to": {"type": "string", "minLength": 1,
                           "description": "International phone number including country code."},
                    "text": {"type": "string", "minLength": 1, "maxLength": 4000},
                },
                "required": ["to", "text"],
                "additionalProperties": False,
            },
        }, {
            "name": "wabridge_send_visit_message",
            "description": (
                "Send the approved WA Bridge site-visit template for a booked, upcoming or missed "
                "visit. The template takes five variables in this order: lead name, property name, "
                "visit time, agent name, reschedule URL."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": list(VISIT_KINDS),
                             "description": "Which lifecycle message to send."},
                    "to": {"type": "string", "minLength": 1,
                           "description": "International phone number including country code."},
                    "lead_name": {"type": "string", "minLength": 1, "maxLength": 120},
                    "property_name": {"type": "string", "minLength": 1, "maxLength": 160},
                    "starts_at": {"type": "string", "minLength": 1,
                                  "description": "Visit start as an ISO 8601 timestamp with a UTC offset."},
                    "agent_name": {"type": "string", "minLength": 1, "maxLength": 120},
                    "reschedule_url": {"type": "string", "minLength": 1, "maxLength": 2048},
                },
                "required": ["kind", "to", "lead_name", "property_name", "starts_at",
                             "agent_name", "reschedule_url"],
                "additionalProperties": False,
            },
        }]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        if action == "wabridge_send_visit_message":
            return self._send_visit(action, params)
        recipient, text = params.get("to"), params.get("text")
        if not isinstance(recipient, str) or not isinstance(text, str):
            raise IntegrationError("wabridge: recipient and text are required")
        client = _BridgeClient(self)
        try:
            WhatsAppTransport(client=client).send(OutboundMessage(to=recipient, text=text))
        except ChannelError:
            if client.error is not None:
                raise client.error from None
            raise IntegrationError("wabridge: invalid message or provider refusal") from None
        raw = client.raw
        if raw is None:
            raise IntegrationError("wabridge: connector did not return a response")
        return self.result(action, self._reference(raw), raw)

    def _send_visit(self, action: str, params: dict) -> AdapterResult:
        try:
            visit = parse_visit(params)
        except VisitInputError as error:
            raise IntegrationError(f"wabridge: {error}") from None
        recipient = params.get("to")
        digits = re.sub(r"\D", "", recipient) if isinstance(recipient, str) else ""
        if not re.fullmatch(r"[1-9][0-9]{6,14}", digits):
            raise IntegrationError("wabridge: recipient must be an international phone number")
        template_id = self.secret(VISIT_TEMPLATE_ENV[str(params["kind"])])
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", template_id):
            raise IntegrationError("wabridge: invalid configured visit template id")
        payload = {
            "app-key": self.secret("WABRIDGE_APP_KEY"),
            "auth-key": self.secret("WABRIDGE_AUTH_KEY"),
            "destination_number": digits,
            "template_id": template_id,
            "device_id": self.secret("WABRIDGE_DEVICE_ID"),
            "variables": whatsapp_body_parameters(visit),
            "button_variable": [],
            "media": "",
            "message": "",
        }
        raw = self.json(self.call("POST", "/api/createmessage", json=payload))
        if raw.get("status") is False:
            raise IntegrationError("wabridge: provider refused the message")
        return self.result(action, self._reference(raw), raw)

    @staticmethod
    def _reference(raw: dict) -> str:
        info = raw.get("data")
        reference = info.get("messageid") if isinstance(info, dict) else None
        if not (isinstance(reference, str) and reference.strip()
                or type(reference) is int and reference > 0):
            raise IntegrationError("wabridge: response lacks a message ID")
        return str(reference)


ADAPTER = WABridgeAdapter()
