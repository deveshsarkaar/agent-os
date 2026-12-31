"""The outreach template library: content, rendering contract and limits.

Nothing here sends anything. These tests pin the copy down (every template in
every channel and language), the validation rules a caller meets, and the size
limits that keep an SMS from turning into three billable segments.
"""

import json
import re

import pytest

from app.integrations.outreach import (
    CHANNELS,
    LANGUAGES,
    MAX_SMS_LENGTH,
    MAX_VARIABLE_LENGTH,
    MAX_WHATSAPP_LENGTH,
    TEMPLATE_KEYS,
    TemplateError,
    catalog,
    render,
    sms_segments,
    tool_definitions,
)
from app.integrations.outreach.templates import TEMPLATES

PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]*)\}")

REQUIRED_KEYS = (
    "portal_lead_reply",
    "budget_area_query",
    "price_sheet",
    "site_visit_confirm",
    "site_visit_reminder",
    "no_show_followup",
    "post_visit_followup",
    "price_drop",
    "rent_reminder",
    "nri_followup",
    "loan_eligibility",
    "review_request",
)

#: One realistic value per variable, so a template can be rendered as a broker
#: would actually send it.
SAMPLE = {
    "lead_name": "Asha Verma",
    "tenant_name": "Rohit Mehta",
    "project_name": "Palm Grove 3BHK",
    "property_name": "Palm Grove Flat 12B",
    "property_type": "3BHK apartment",
    "price_range": "Rs 1.45 crore - Rs 1.90 crore",
    "price_sheet_url": "https://gharleads.example/palm-grove/price-sheet.pdf",
    "visit_time": "Sat 03 Jan 2026, 11:00 AM IST",
    "site_address": "Palm Grove, Sector 76, Noida",
    "reschedule_url": "https://gharleads.example/visit/reschedule?id=42",
    "agent_name": "Ravi Sharma",
    "agent_phone": "+91 98765 43210",
    "old_price": "Rs 1.90 crore",
    "new_price": "Rs 1.72 crore",
    "valid_until": "31 Jan 2026",
    "rent_amount": "Rs 42,000",
    "due_date": "05 Jan 2026",
    "payment_link": "https://gharleads.example/pay/rent-12b",
    "video_call_url": "https://meet.example/palm-grove-walkthrough",
    "loan_amount": "Rs 1.20 crore",
    "emi_amount": "Rs 1,04,500",
    "bank_name": "HDFC Bank",
    "review_url": "https://g.page/r/gharleads/review",
}


def values_for(template):
    return {name: SAMPLE[name] for name in template.variables}


def all_variants():
    for template in TEMPLATES:
        for channel in CHANNELS:
            for language in LANGUAGES:
                yield template, channel, language


# --------------------------------------------------------------------------
# The library itself
# --------------------------------------------------------------------------

def test_catalog_lists_the_twelve_templates_the_brief_asks_for():
    entries = catalog()
    assert [entry["key"] for entry in entries] == list(REQUIRED_KEYS)
    assert TEMPLATE_KEYS == REQUIRED_KEYS
    for entry in entries:
        assert entry["channels"] == list(CHANNELS)
        assert entry["languages"] == list(LANGUAGES)
        assert entry["variables"], entry["key"]
        assert entry["title"] and entry["description"], entry["key"]


def test_catalog_is_stable_json():
    first = json.dumps(catalog(), sort_keys=True)
    second = json.dumps(catalog(), sort_keys=True)
    assert first == second
    assert len(json.loads(first)) == 12


def test_every_template_declares_exactly_the_placeholders_it_uses():
    for template in TEMPLATES:
        declared = set(template.variables)
        assert len(declared) == len(template.variables), template.key
        for channel in ("whatsapp", "sms"):
            for language in LANGUAGES:
                used = set(PLACEHOLDER.findall(template.__dict__[channel][language]))
                assert used == declared, (template.key, channel, language)
        for language in LANGUAGES:
            subject, body = template.email[language]
            used = set(PLACEHOLDER.findall(subject)) | set(PLACEHOLDER.findall(body))
            assert used == declared, (template.key, "email", language)


def test_hinglish_copy_is_roman_script():
    # Hinglish here means roman script, so every provider's GSM-7 path keeps
    # working and no message turns into UCS-2 on the way out.
    for template in TEMPLATES:
        for channel in ("whatsapp", "sms"):
            text = template.__dict__[channel]["hinglish"]
            assert all(ord(char) < 128 for char in text), (template.key, channel)
        subject, body = template.email["hinglish"]
        assert all(ord(char) < 128 for char in subject + body), template.key


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------

@pytest.mark.parametrize("template,channel,language", list(all_variants()))
def test_every_template_renders_in_every_channel_and_language(template, channel, language):
    message = render(template.key, channel, language, values_for(template))
    assert message.template == template.key
    assert message.channel == channel
    assert message.language == language
    assert message.body.strip()
    assert "{" not in message.body and "}" not in message.body
    for name, value in values_for(template).items():
        assert value in message.body or value in (message.subject or ""), (template.key, name)
    if channel == "email":
        assert message.subject and message.html
        assert message.sms_segments is None
    elif channel == "sms":
        assert message.subject is None and message.html is None
        assert message.sms_segments and message.sms_segments <= 2
        assert len(message.body) <= MAX_SMS_LENGTH
    else:
        assert message.subject is None
        assert len(message.body) <= MAX_WHATSAPP_LENGTH


@pytest.mark.parametrize("template", TEMPLATES, ids=[t.key for t in TEMPLATES])
def test_hinglish_and_english_are_different_messages(template):
    values = values_for(template)
    for channel in CHANNELS:
        hinglish = render(template.key, channel, "hinglish", values)
        english = render(template.key, channel, "en", values)
        assert hinglish.body != english.body, (template.key, channel)
        if channel == "email":
            assert hinglish.subject != english.subject, template.key


def test_render_is_pure():
    template = TEMPLATES[0]
    values = values_for(template)
    first = render(template.key, "whatsapp", "en", values)
    second = render(template.key, "whatsapp", "en", values)
    assert first == second
    assert values == values_for(template)  # the caller's dict is not mutated


def test_email_html_escapes_every_value():
    values = dict(values_for(TEMPLATES[0]))
    values["lead_name"] = '<script>alert("x")</script>'
    message = render("portal_lead_reply", "email", "en", values)
    assert "<script>" not in message.html
    assert "&lt;script&gt;" in message.html
    assert '<script>alert("x")</script>' in message.body  # plain text keeps the value as given


def test_email_html_breaks_paragraphs():
    message = render("site_visit_confirm", "email", "en",
                     values_for(next(t for t in TEMPLATES if t.key == "site_visit_confirm")))
    assert message.html.startswith("<div>") and message.html.endswith("</div>")
    assert message.html.count("<p>") >= 3


def test_sms_segments_are_counted_by_character_set():
    assert sms_segments("") == 1
    assert sms_segments("a" * 160) == 1
    assert sms_segments("a" * 161) == 2
    assert sms_segments("a" * 321) == 3
    # Anything outside GSM-7 goes out as UCS-2 at 70 characters per segment.
    assert sms_segments("नमस्ते") == 1
    assert sms_segments("नमस्ते" * 20) == 2


# --------------------------------------------------------------------------
# What a caller gets wrong
# --------------------------------------------------------------------------

def test_missing_variable_names_the_field():
    values = values_for(TEMPLATES[0])
    del values["agent_phone"]
    with pytest.raises(TemplateError, match="missing variables: agent_phone"):
        render("portal_lead_reply", "whatsapp", "en", values)


def test_unknown_variable_is_rejected():
    values = dict(values_for(TEMPLATES[0]), agent_phone_number="+91 90000 00000")
    with pytest.raises(TemplateError, match="unknown variables: agent_phone_number"):
        render("portal_lead_reply", "whatsapp", "en", values)


@pytest.mark.parametrize(
    "template_key,channel,language",
    [("not_a_template", "whatsapp", "en"),
     ("portal_lead_reply", "push", "en"),
     ("portal_lead_reply", "whatsapp", "hindi")],
)
def test_unknown_template_channel_or_language_is_rejected(template_key, channel, language):
    values = values_for(TEMPLATES[0])
    with pytest.raises(TemplateError):
        render(template_key, channel, language, values)


@pytest.mark.parametrize(
    "bad_value",
    ["", "   ", "line\nbreak", "bell\x07", "x" * (MAX_VARIABLE_LENGTH + 1), 42],
)
def test_unusable_values_are_rejected(bad_value):
    values = dict(values_for(TEMPLATES[0]), lead_name=bad_value)
    with pytest.raises(TemplateError):
        render("portal_lead_reply", "whatsapp", "en", values)


def test_variables_must_be_an_object():
    with pytest.raises(TemplateError, match="variables must be an object"):
        render("portal_lead_reply", "whatsapp", "en", ["lead_name"])


def test_oversized_sms_is_an_error_not_a_third_segment():
    long = "x" * MAX_VARIABLE_LENGTH
    values = {
        "tenant_name": long, "property_name": long, "rent_amount": long,
        "due_date": long, "payment_link": long,
    }
    with pytest.raises(TemplateError, match="over the 320 limit"):
        render("rent_reminder", "sms", "en", values)


# --------------------------------------------------------------------------
# What a host exposes
# --------------------------------------------------------------------------

def test_tool_definitions_are_read_only_and_complete():
    tools = tool_definitions()
    names = [tool["name"] for tool in tools]
    assert names == ["outreach_template_list", "outreach_template_render"]
    for tool in tools:
        assert tool["approval_class"] == "read"
        assert tool["description"]
        assert tool["input_schema"]["type"] == "object"
    render_tool = tools[1]
    assert render_tool["input_schema"]["required"] == ["template", "channel", "language", "variables"]
    assert render_tool["input_schema"]["properties"]["template"]["enum"] == list(TEMPLATE_KEYS)
    assert render_tool["input_schema"]["properties"]["channel"]["enum"] == list(CHANNELS)
    assert render_tool["input_schema"]["properties"]["language"]["enum"] == list(LANGUAGES)
