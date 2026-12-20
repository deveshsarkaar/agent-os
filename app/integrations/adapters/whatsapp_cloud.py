"""WhatsApp Cloud API, without switching to the WA Bridge transport."""

import re

from .base import Adapter, AdapterResult, IntegrationError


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
        }]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        phone_id = self.secret("WHATSAPP_PHONE_ID")
        if not re.fullmatch(r"[0-9]+", phone_id):
            raise IntegrationError("whatsapp_cloud: invalid configured phone ID")
        recipient = params.get("to")
        if not isinstance(recipient, str) or not re.fullmatch(r"\+?[1-9][0-9]{6,14}", recipient):
            raise IntegrationError("whatsapp_cloud: recipient must be an international phone number")
        body = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": recipient}
        if action == "whatsapp_cloud_send_text":
            text = params.get("text")
            if not isinstance(text, str) or not text.strip() or len(text) > 4096:
                raise IntegrationError("whatsapp_cloud: text must be nonempty and at most 4096 characters")
            body.update(type="text", text={"body": text})
        else:
            name, language = params.get("template_name"), params.get("language_code")
            if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9_]+", name):
                raise IntegrationError("whatsapp_cloud: an approved template name is required")
            if not isinstance(language, str) or not language.strip():
                raise IntegrationError("whatsapp_cloud: template language code is required")
            template = {"name": name, "language": {"code": language}}
            if "components" in params:
                components = params["components"]
                if not isinstance(components, list) or not all(isinstance(value, dict) for value in components):
                    raise IntegrationError("whatsapp_cloud: components must be an array of objects")
                template["components"] = components
            body.update(type="template", template=template)
        response = self.call("POST", f"/{phone_id}/messages", json=body,
                             headers={"Authorization": f"Bearer {self.secret('WHATSAPP_TOKEN')}"})
        raw = self.json(response)
        messages = raw.get("messages")
        if not isinstance(messages, list) or not messages or not isinstance(messages[0], dict):
            raise IntegrationError("whatsapp_cloud: response lacks a message ID")
        reference = messages[0].get("id")
        if not isinstance(reference, str) or not reference.strip():
            raise IntegrationError("whatsapp_cloud: response lacks a message ID")
        return self.result(action, reference, raw)


ADAPTER = WhatsAppCloudAdapter()
