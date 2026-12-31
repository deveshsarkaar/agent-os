"""WhatsApp Cloud API, without switching to the WA Bridge transport."""

import os
import re

from ..webhook_security import WebhookRejected, verify_webhook
from ._receipts import (
    MAX_BODY_BYTES,
    ReceiptError,
    parse_whatsapp_statuses,
    validate_tracking_id,
)
from ._visit_messages import VISIT_KINDS, VisitInputError, parse_visit, whatsapp_body_parameters
from .base import Adapter, AdapterResult, IntegrationError

# One approved template per visit lifecycle message. Template names are
# account-specific, so they are configuration, not code.
VISIT_TEMPLATE_ENV = {
    "confirmation": "WHATSAPP_VISIT_TEMPLATE_CONFIRMATION",
    "reminder": "WHATSAPP_VISIT_TEMPLATE_REMINDER",
    "no_show_recovery": "WHATSAPP_VISIT_TEMPLATE_NO_SHOW_RECOVERY",
}


class WhatsAppCloudAdapter(Adapter):
    key = "whatsapp_cloud"
    department = "outreach"
    auth = ("WHATSAPP_TOKEN", "WHATSAPP_PHONE_ID")
    base_url = "https://graph.facebook.com/v23.0"

    def tools(self) -> list[dict]:
        recipient = {"type": "string", "pattern": r"^\+?[1-9][0-9]{6,14}$",
                     "description": "International phone number including country code."}
        return [{
            "name": "whatsapp_cloud_send_text",
            "description": "Send free-form text within the WhatsApp customer service window.",
            "input_schema": {
                "type": "object",
                "properties": {"to": recipient, "text": {"type": "string", "minLength": 1, "maxLength": 4096}},
                "required": ["to", "text"],
                "additionalProperties": False,
            },
        }, {
            "name": "whatsapp_cloud_send_template",
            "description": "Send an approved WhatsApp message template for the selected language.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "to": recipient,
                    "template_name": {"type": "string", "pattern": "^[a-z0-9_]+$"},
                    "language_code": {"type": "string", "minLength": 1},
                    "components": {"type": "array", "items": {"type": "object"},
                                   "description": "Optional Meta template components and their parameters."},
                },
                "required": ["to", "template_name", "language_code"],
                "additionalProperties": False,
            },
        }, {
            "name": "whatsapp_cloud_send_visit_message",
            "description": (
                "Send the approved site-visit template for a booked, upcoming or missed visit. "
                "The approved template must take five body parameters in this order: lead name, "
                "property name, visit time, agent name, reschedule URL."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": list(VISIT_KINDS),
                             "description": "Which lifecycle message to send."},
                    "to": recipient,
                    "lead_name": {"type": "string", "minLength": 1, "maxLength": 120},
                    "property_name": {"type": "string", "minLength": 1, "maxLength": 160},
                    "starts_at": {"type": "string", "minLength": 1,
                                  "description": "Visit start as an ISO 8601 timestamp with a UTC offset."},
                    "agent_name": {"type": "string", "minLength": 1, "maxLength": 120},
                    "reschedule_url": {"type": "string", "minLength": 1, "maxLength": 2048},
                    "tracking_id": {
                        "type": "string", "minLength": 1, "maxLength": 512,
                        "description": (
                            "Your own reference for this message, e.g. the visit id. The provider "
                            "echoes it on every delivery receipt for the message."
                        ),
                    },
                },
                "required": ["kind", "to", "lead_name", "property_name", "starts_at",
                             "agent_name", "reschedule_url"],
                "additionalProperties": False,
            },
        }, {
            "name": "whatsapp_cloud_parse_delivery_receipts",
            "description": (
                "Verify a WhatsApp Cloud status callback (X-Hub-Signature-256 over the raw body) "
                "and normalize it into delivery receipts: which message, which state, when, and "
                "the tracking id the send echoed back. Parses locally and sends no request."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "raw_body": {
                        "type": "string", "minLength": 1,
                        "description": "The exact request body the provider sent, before any JSON parsing.",
                    },
                    "signature": {
                        "type": "string", "minLength": 1,
                        "description": "The X-Hub-Signature-256 header value, as sha256=<hex>.",
                    },
                },
                "required": ["raw_body", "signature"],
                "additionalProperties": False,
            },
        }]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        if action == "whatsapp_cloud_parse_delivery_receipts":
            return self._delivery_receipts(action, params)
        phone_id = self.secret("WHATSAPP_PHONE_ID")
        if not re.fullmatch(r"[0-9]+", phone_id):
            raise IntegrationError("whatsapp_cloud: invalid configured phone ID")
        recipient = self._recipient(params.get("to"))
        if action == "whatsapp_cloud_send_text":
            body = self._text_body(recipient, params.get("text"))
        elif action == "whatsapp_cloud_send_template":
            body = self._template_body(recipient, params)
        elif action == "whatsapp_cloud_send_visit_message":
            body = self._visit_body(recipient, params)
        else:  # unreachable: Adapter.execute already matched the tool name
            raise IntegrationError("whatsapp_cloud: unknown action")
        response = self.call("POST", f"/{phone_id}/messages", json=body,
                             headers={"Authorization": f"Bearer {self.secret('WHATSAPP_TOKEN')}"})
        raw = self.json(response)
        return self.result(action, self._message_id(raw), raw)

    @staticmethod
    def _recipient(recipient: object) -> str:
        if not isinstance(recipient, str) or not re.fullmatch(r"\+?[1-9][0-9]{6,14}", recipient):
            raise IntegrationError("whatsapp_cloud: recipient must be an international phone number")
        return recipient

    def _text_body(self, recipient: str, text: object) -> dict:
        if not isinstance(text, str) or not text.strip() or len(text) > 4096:
            raise IntegrationError("whatsapp_cloud: text must be nonempty and at most 4096 characters")
        return {"messaging_product": "whatsapp", "recipient_type": "individual",
                "to": recipient, "type": "text", "text": {"body": text}}

    @staticmethod
    def _template(body: dict, recipient: str) -> dict:
        return {"messaging_product": "whatsapp", "recipient_type": "individual",
                "to": recipient, "type": "template", "template": body}

    def _template_body(self, recipient: str, params: dict) -> dict:
        name, language = params.get("template_name"), params.get("language_code")
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9_]+", name):
            raise IntegrationError("whatsapp_cloud: an approved template name is required")
        if not isinstance(language, str) or not language.strip():
            raise IntegrationError("whatsapp_cloud: template language code is required")
        template: dict = {"name": name, "language": {"code": language}}
        if "components" in params:
            template["components"] = self._components(params["components"])
        return self._template(template, recipient)

    def _visit_body(self, recipient: str, params: dict) -> dict:
        try:
            visit = parse_visit(params)
        except VisitInputError as error:
            raise IntegrationError(f"whatsapp_cloud: {error}") from None
        env_name = VISIT_TEMPLATE_ENV[str(params["kind"])]
        name = self.secret(env_name)
        if not re.fullmatch(r"[a-z0-9_]+", name):
            raise IntegrationError("whatsapp_cloud: invalid configured visit template name")
        language = os.getenv("WHATSAPP_TEMPLATE_LANGUAGE", "en").strip() or "en"
        components = [{
            "type": "body",
            "parameters": [{"type": "text", "text": value}
                           for value in whatsapp_body_parameters(visit)],
        }]
        body = self._template({"name": name, "language": {"code": language},
                               "components": components}, recipient)
        try:
            tracking_id = validate_tracking_id(params.get("tracking_id"))
        except ReceiptError as error:
            raise IntegrationError(f"whatsapp_cloud: {error}") from None
        if tracking_id is not None:
            # The provider echoes this on every status for the message, which is
            # how a receipt is matched back to the visit it belongs to.
            body["biz_opaque_callback_data"] = tracking_id
        return body

    def _delivery_receipts(self, action: str, params: dict) -> AdapterResult:
        """Verify and normalize one status callback; nothing leaves the process."""
        raw, signature = params.get("raw_body"), params.get("signature")
        if not isinstance(raw, str) or not raw.strip():
            raise IntegrationError("whatsapp_cloud: raw_body is required")
        if not isinstance(signature, str) or not signature.strip():
            raise IntegrationError("whatsapp_cloud: signature is required")
        body = raw.encode("utf-8")
        if len(body) > MAX_BODY_BYTES:
            raise IntegrationError("whatsapp_cloud: raw_body is too large")
        try:
            event = verify_webhook("whatsapp_cloud", {"X-Hub-Signature-256": signature}, body)
        except WebhookRejected as error:
            # ``reason`` is a fixed code from the verifier, never request data.
            raise IntegrationError(f"whatsapp_cloud: webhook rejected ({error.reason})") from None
        try:
            receipts = parse_whatsapp_statuses(event.payload)
        except ReceiptError as error:
            raise IntegrationError(f"whatsapp_cloud: {error}") from None
        return self.result(action, "", {"count": len(receipts),
                                        "receipts": [receipt.as_dict() for receipt in receipts]})

    @staticmethod
    def _components(components: object) -> list[dict]:
        if not isinstance(components, list) or not all(isinstance(value, dict) for value in components):
            raise IntegrationError("whatsapp_cloud: components must be an array of objects")
        return components

    @staticmethod
    def _message_id(raw: dict) -> str:
        messages = raw.get("messages")
        if not isinstance(messages, list) or not messages or not isinstance(messages[0], dict):
            raise IntegrationError("whatsapp_cloud: response lacks a message ID")
        reference = messages[0].get("id")
        if not isinstance(reference, str) or not reference.strip():
            raise IntegrationError("whatsapp_cloud: response lacks a message ID")
        return reference


ADAPTER = WhatsAppCloudAdapter()
