"""Wrap the existing WA Bridge connector with the integration HTTP client."""

import httpx

from app.connectors.base import ChannelError, OutboundMessage
from app.connectors.whatsapp import WABRIDGE, WhatsAppTransport

from .base import Adapter, AdapterResult, IntegrationError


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
        }]

    def _execute(self, action: str, params: dict) -> AdapterResult:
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
        info = raw.get("data")
        reference = info.get("messageid") if isinstance(info, dict) else None
        if not (isinstance(reference, str) and reference.strip() or type(reference) is int and reference > 0):
            raise IntegrationError("wabridge: response lacks a message ID")
        return self.result(action, str(reference), raw)


ADAPTER = WABridgeAdapter()
