"""Render the real-estate outreach templates for WhatsApp, email and SMS.

The templates themselves live in :mod:`app.integrations.outreach.templates`;
this module owns the contract around them:

* the caller names a template, a channel and a language and passes the values;
* every declared variable must be present, nothing else is accepted, so a typo
  in a variable name fails loudly instead of leaving a placeholder in a message
  that goes to a real lead;
* values are single-line, length-bounded and control-character free;
* a rendered message is checked against the channel's practical size, so an
  oversized SMS or WhatsApp body is an error here rather than a provider
  rejection later;
* email gets an HTML alternative with every value escaped.

Rendering is pure: no network, no environment, no clock. The same inputs always
produce the same message, which is what makes the output safe to test and to
store in an audit row.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from html import escape
from typing import Any, Mapping

from .templates import CHANNELS, LANGUAGES, TEMPLATES, Template

__all__ = [
    "CHANNELS",
    "LANGUAGES",
    "MAX_SMS_LENGTH",
    "MAX_VARIABLE_LENGTH",
    "MAX_WHATSAPP_LENGTH",
    "RenderedMessage",
    "TEMPLATE_KEYS",
    "TemplateError",
    "catalog",
    "render",
    "sms_segments",
    "tool_definitions",
]

TEMPLATE_KEYS: tuple[str, ...] = tuple(template.key for template in TEMPLATES)
_BY_KEY: dict[str, Template] = {template.key: template for template in TEMPLATES}

#: A single value is a name, a price, a URL or a date - not a paragraph.
MAX_VARIABLE_LENGTH = 200
#: WhatsApp rejects a text body over 4096 characters; our longest template is
#: far shorter, so anything near this ceiling means the caller passed prose.
MAX_WHATSAPP_LENGTH = 1024
#: Two GSM-7 segments. A third segment costs the tenant money on every send.
MAX_SMS_LENGTH = 320

_GSM7 = frozenset(
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
)
_PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]*)\}")


class TemplateError(ValueError):
    """The template, channel, language or a value is not usable as given."""


@dataclass(frozen=True)
class RenderedMessage:
    """One message, ready for a provider adapter to send."""

    template: str
    channel: str
    language: str
    body: str
    subject: str | None = None
    html: str | None = None
    variables: tuple[str, ...] = ()
    sms_segments: int | None = None


def _choice(value: object, allowed: tuple[str, ...], field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise TemplateError(f"{field} must be one of: " + ", ".join(allowed))
    return value


def _template(key: object) -> Template:
    if not isinstance(key, str) or key not in _BY_KEY:
        raise TemplateError("unknown template: " + (key if isinstance(key, str) else repr(key)))
    return _BY_KEY[key]


def _values(template: Template, variables: object) -> dict[str, str]:
    """Validate the caller's values against the template's declared variables."""
    if not isinstance(variables, Mapping):
        raise TemplateError("variables must be an object")
    missing = [name for name in template.variables if name not in variables]
    if missing:
        raise TemplateError(
            f"{template.key}: missing variables: " + ", ".join(missing)
        )
    unknown = [name for name in variables if name not in template.variables]
    if unknown:
        raise TemplateError(
            f"{template.key}: unknown variables: " + ", ".join(sorted(map(str, unknown)))
        )
    cleaned: dict[str, str] = {}
    for name in template.variables:
        value = variables[name]
        if not isinstance(value, str):
            raise TemplateError(f"{template.key}: {name} must be a string")
        value = value.strip()
        if not value or len(value) > MAX_VARIABLE_LENGTH:
            raise TemplateError(
                f"{template.key}: {name} must be 1 to {MAX_VARIABLE_LENGTH} characters"
            )
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise TemplateError(f"{template.key}: {name} must not contain control characters")
        cleaned[name] = value
    return cleaned


def _substitute(template: Template, text: str, values: dict[str, str]) -> str:
    rendered = _PLACEHOLDER.sub(lambda match: values[match.group(1)], text)
    if "{" in rendered or "}" in rendered:
        # A template that mentions an undeclared placeholder would otherwise
        # reach a lead with braces in it.
        raise TemplateError(f"{template.key}: template contains an undeclared placeholder")
    return rendered


def sms_segments(body: str) -> int:
    """How many SMS segments a body needs, by character count.

    GSM-7 text fits 160 characters per segment and anything outside that set is
    sent as UCS-2 at 70. Concatenation headers are not counted; the point is to
    catch a template that quietly grew past two segments.
    """
    if not isinstance(body, str):
        raise TemplateError("body must be a string")
    per_segment = 160 if all(char in _GSM7 for char in body) else 70
    return max(1, math.ceil(len(body) / per_segment))


def _email_html(body: str) -> str:
    """A plain, escaped HTML alternative: one paragraph per blank-line block."""
    paragraphs = [block for block in body.split("\n\n") if block.strip()]
    return "<div>" + "".join(
        "<p>" + escape(block.strip(), quote=True).replace("\n", "<br>") + "</p>"
        for block in paragraphs
    ) + "</div>"


def render(
    template_key: str,
    channel: str,
    language: str,
    variables: Mapping[str, str],
) -> RenderedMessage:
    """Render one template for one channel and language."""
    template = _template(template_key)
    channel = _choice(channel, CHANNELS, "channel")
    language = _choice(language, LANGUAGES, "language")
    values = _values(template, variables)

    if channel == "email":
        subject, body = template.email[language]
        rendered_body = _substitute(template, body, values)
        return RenderedMessage(
            template=template.key,
            channel=channel,
            language=language,
            subject=_substitute(template, subject, values),
            body=rendered_body,
            html=_email_html(rendered_body),
            variables=template.variables,
        )

    if channel == "whatsapp":
        body = _substitute(template, template.whatsapp[language], values)
        if len(body) > MAX_WHATSAPP_LENGTH:
            raise TemplateError(
                f"{template.key}: whatsapp body is {len(body)} characters, "
                f"over the {MAX_WHATSAPP_LENGTH} limit"
            )
        return RenderedMessage(
            template=template.key,
            channel=channel,
            language=language,
            body=body,
            variables=template.variables,
        )

    body = _substitute(template, template.sms[language], values)
    if len(body) > MAX_SMS_LENGTH:
        raise TemplateError(
            f"{template.key}: sms body is {len(body)} characters, "
            f"over the {MAX_SMS_LENGTH} limit"
        )
    return RenderedMessage(
        template=template.key,
        channel=channel,
        language=language,
        body=body,
        variables=template.variables,
        sms_segments=sms_segments(body),
    )


def catalog() -> list[dict[str, Any]]:
    """The library as data: what a host needs to offer these templates."""
    return [
        {
            "key": template.key,
            "title": template.title,
            "description": template.description,
            "variables": list(template.variables),
            "channels": list(CHANNELS),
            "languages": list(LANGUAGES),
        }
        for template in TEMPLATES
    ]


def tool_definitions() -> list[dict[str, Any]]:
    """MCP-shaped tools for a host that exposes this library to an agent.

    Both tools are read-only: they compose text and send nothing. A host that
    exposes them must still route the result through an outreach adapter, whose
    own approval class decides whether sending needs the tenant's approval.
    """
    return [
        {
            "name": "outreach_template_list",
            "description": (
                "List the real-estate outreach templates, their variables, channels "
                "and languages."
            ),
            "approval_class": "read",
            "input_schema": {"type": "object", "additionalProperties": False, "properties": {}},
        },
        {
            "name": "outreach_template_render",
            "description": (
                "Render one outreach template for WhatsApp, email or SMS in Hinglish "
                "or English. Composes text only and sends nothing."
            ),
            "approval_class": "read",
            "input_schema": {
                "type": "object",
                "additionalProperties": False,
                "required": ["template", "channel", "language", "variables"],
                "properties": {
                    "template": {"type": "string", "enum": list(TEMPLATE_KEYS)},
                    "channel": {"type": "string", "enum": list(CHANNELS)},
                    "language": {"type": "string", "enum": list(LANGUAGES)},
                    "variables": {"type": "object"},
                },
            },
        },
    ]
