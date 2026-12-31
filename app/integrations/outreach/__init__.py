"""Real-estate outreach templates and their renderer.

Twelve messages a brokerage sends every day - portal lead replies, budget and
area questions, price sheets, visit confirmation and reminders, no-show and
post-visit follow-ups, price drops, rent reminders, NRI follow-ups, loan
eligibility and review requests - each in Hinglish and English, in WhatsApp,
email and SMS shapes.

    from app.integrations.outreach import render

    message = render(
        "site_visit_confirm", "whatsapp", "hinglish",
        {"lead_name": "Asha Verma", "project_name": "Palm Grove 3BHK",
         "visit_time": "Sat 03 Jan 2026, 11:00 AM IST",
         "site_address": "Palm Grove, Sector 76, Noida",
         "agent_name": "Ravi Sharma", "agent_phone": "+91 98765 43210"},
    )
    message.body

Rendering composes text and touches nothing else. Sending is the job of the
outreach adapters, which own their own credentials and approval classes.
"""
from .library import (
    CHANNELS,
    LANGUAGES,
    MAX_SMS_LENGTH,
    MAX_VARIABLE_LENGTH,
    MAX_WHATSAPP_LENGTH,
    TEMPLATE_KEYS,
    RenderedMessage,
    TemplateError,
    catalog,
    render,
    sms_segments,
    tool_definitions,
)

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
