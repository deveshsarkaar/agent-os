"""Machine-readable manifests for the standalone IT provider adapters.

A manifest is the one description a tool host needs to decide whether and how
to expose an adapter: the credential environment variables that must be set,
the provider scopes that credential needs, and the approval class of every
tool the adapter publishes.

Approval classes
    ``read``   returns provider data and changes nothing on the provider side.
    ``write``  creates or changes provider state, or sends a message the
               provider does not bill per unit.
    ``paid``   commits the tenant to a metered charge (a call, an SMS, a
               WhatsApp template message, an e-signing run, avatar video
               credits) or creates a payable instrument such as a payment
               link.

An adapter's own ``approval_class`` is the highest class among its tools.
Scopes are the minimum provider scopes the tools need; they are empty for
providers that authenticate with a static key instead of OAuth.

Nothing here reads the environment or performs a request, so importing this
module never exposes or validates a credential. Only the names of the
required variables are published, never their values.
"""
from __future__ import annotations

import re
from typing import Any

from . import ALL_ADAPTERS, get_adapter
from .base import Adapter

SCHEMA_VERSION = "1.0"
APPROVAL_CLASSES = ("read", "write", "paid")
AUTH_KINDS = ("api_key", "basic_auth", "bearer_token", "oauth2_token", "webhook_token")
DEPARTMENTS = ("calling", "outreach", "sales", "lead_research", "content")

# The JSON Schema a manifest must satisfy. It is published with every manifest
# so a consumer can validate one without importing this module's validator.
MANIFEST_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Agent OS integration adapter manifest",
    "type": "object",
    "additionalProperties": False,
    "required": [
        "schema_version", "key", "name", "department", "base_url",
        "auth", "approval_class", "tools",
    ],
    "properties": {
        "schema_version": {"type": "string", "enum": [SCHEMA_VERSION]},
        "key": {"type": "string", "pattern": "^[a-z][a-z0-9_]{1,63}$"},
        "name": {"type": "string", "minLength": 1},
        "department": {"type": "string", "enum": list(DEPARTMENTS)},
        "base_url": {"type": "string", "pattern": "^https://"},
        "auth": {
            "type": "object",
            "additionalProperties": False,
            "required": ["kind", "env", "scopes"],
            "properties": {
                "kind": {"type": "string", "enum": list(AUTH_KINDS)},
                "env": {
                    "type": "array",
                    "minItems": 1,
                    "items": {"type": "string", "pattern": "^[A-Z][A-Z0-9_]{1,63}$"},
                },
                "scopes": {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1},
                },
            },
        },
        "approval_class": {"type": "string", "enum": list(APPROVAL_CLASSES)},
        "tools": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "description", "approval_class", "input_schema"],
                "properties": {
                    "name": {"type": "string", "pattern": "^[A-Za-z0-9_-]{1,128}$"},
                    "description": {"type": "string", "minLength": 1},
                    "approval_class": {"type": "string", "enum": list(APPROVAL_CLASSES)},
                    "input_schema": {
                        "type": "object",
                        "required": ["type"],
                        "properties": {"type": {"const": "object"}},
                    },
                },
            },
        },
    },
}

# Per-adapter declarations. Everything except the fields below is read from
# the adapter itself, so a manifest can never drift from the tools it serves.
_DECLARED: dict[str, dict[str, Any]] = {
    "twilio_voice": {
        "name": "Twilio Programmable Voice",
        "auth_kind": "basic_auth",
        "scopes": [],
        "tools": {"twilio_voice_create_call": "paid"},
    },
    "exotel": {
        "name": "Exotel",
        "auth_kind": "basic_auth",
        "scopes": [],
        "tools": {
            "exotel_connect_call": "paid",
            "exotel_get_call": "read",
            "exotel_list_calls": "read",
            "exotel_call_event": "read",
        },
    },
    "vapi": {
        "name": "Vapi",
        "auth_kind": "bearer_token",
        "scopes": [],
        "tools": {
            "vapi_create_call": "paid",
            "vapi_get_call": "read",
            "vapi_list_calls": "read",
            "vapi_update_call": "write",
            "vapi_delete_call": "write",
            "vapi_call_event": "read",
        },
    },
    "retell": {
        "name": "Retell AI",
        "auth_kind": "bearer_token",
        "scopes": [],
        "tools": {"retell_create_phone_call": "paid"},
    },
    "plivo": {
        "name": "Plivo",
        "auth_kind": "basic_auth",
        "scopes": [],
        "tools": {"plivo_create_call": "paid"},
    },
    "knowlarity": {
        "name": "Knowlarity",
        "auth_kind": "api_key",
        "scopes": [],
        "tools": {"knowlarity_make_call": "paid"},
    },
    "resend": {
        "name": "Resend",
        "auth_kind": "bearer_token",
        "scopes": [],
        "tools": {
            "resend_send_email": "write",
            "resend_send_visit_email": "write",
        },
    },
    "sendgrid": {
        "name": "SendGrid",
        "auth_kind": "bearer_token",
        "scopes": [],
        "tools": {
            "sendgrid_send_email": "write",
            "sendgrid_send_visit_email": "write",
        },
    },
    "brevo": {
        "name": "Brevo",
        "auth_kind": "api_key",
        "scopes": [],
        "tools": {
            "brevo_send_email": "write",
            "brevo_send_visit_email": "write",
        },
    },
    "telegram": {
        "name": "Telegram Bot API",
        "auth_kind": "api_key",
        "scopes": [],
        "tools": {"telegram_send_message": "write"},
    },
    "whatsapp_cloud": {
        "name": "WhatsApp Cloud API",
        "auth_kind": "bearer_token",
        "scopes": ["whatsapp_business_messaging", "whatsapp_business_management"],
        "tools": {
            "whatsapp_cloud_send_text": "write",
            "whatsapp_cloud_send_template": "paid",
            "whatsapp_cloud_send_visit_message": "paid",
            "whatsapp_cloud_parse_delivery_receipts": "read",
            "whatsapp_cloud_list_templates": "read",
            "whatsapp_cloud_create_template": "write",
        },
    },
    "wabridge": {
        "name": "Wabridge",
        "auth_kind": "api_key",
        "scopes": [],
        "tools": {
            "wabridge_send_text": "write",
            "wabridge_send_visit_message": "paid",
        },
    },
    "hubspot": {
        "name": "HubSpot",
        "auth_kind": "bearer_token",
        "scopes": [
            "crm.objects.contacts.write",
            "crm.objects.deals.read",
            "crm.objects.deals.write",
        ],
        "tools": {
            "hubspot_create_contact": "write",
            "hubspot_update_contact": "write",
            "hubspot_create_deal_note": "write",
            "hubspot_update_deal_stage": "write",
            "hubspot_find_deal": "read",
            "hubspot_update_lead_stage": "write",
            "hubspot_create_deal": "write",
        },
    },
    "zoho_crm": {
        "name": "Zoho CRM",
        "auth_kind": "oauth2_token",
        "scopes": [
            "ZohoCRM.modules.leads.CREATE",
            "ZohoCRM.modules.deals.CREATE",
            "ZohoCRM.modules.deals.UPDATE",
            "ZohoCRM.modules.deals.READ",
            "ZohoCRM.settings.fields.READ",
        ],
        "tools": {
            "zoho_crm_create_lead": "write",
            "zoho_crm_update_deal_stage": "write",
            "zoho_crm_update_lead_stage": "write",
            "zoho_crm_find_deal": "read",
            "zoho_crm_create_deal": "write",
            "zoho_crm_list_deal_stages": "read",
        },
    },
    "freshsales": {
        "name": "Freshsales",
        "auth_kind": "api_key",
        "scopes": [],
        "tools": {
            "freshsales_create_contact": "write",
            "freshsales_find_contact": "read",
            "freshsales_create_deal": "write",
            "freshsales_list_deal_stages": "read",
        },
    },
    "zoho_bigin": {
        "name": "Zoho Bigin",
        "auth_kind": "oauth2_token",
        "scopes": [
            "ZohoBigin.modules.contacts.CREATE",
            "ZohoBigin.modules.contacts.READ",
            "ZohoBigin.modules.pipelines.CREATE",
            "ZohoBigin.settings.fields.READ",
        ],
        "tools": {
            "zoho_bigin_create_contact": "write",
            "zoho_bigin_find_contact": "read",
            "zoho_bigin_create_pipeline_record": "write",
            "zoho_bigin_list_pipeline_stages": "read",
        },
    },
    "pipedrive": {
        "name": "Pipedrive",
        "auth_kind": "api_key",
        "scopes": [],
        "tools": {
            "pipedrive_create_person": "write",
            "pipedrive_create_deal": "write",
        },
    },
    "razorpay": {
        "name": "Razorpay",
        "auth_kind": "basic_auth",
        "scopes": [],
        "tools": {"razorpay_create_payment_link": "paid"},
    },
    "stripe": {
        "name": "Stripe",
        "auth_kind": "bearer_token",
        "scopes": [],
        "tools": {"stripe_create_payment_link": "paid"},
    },
    "google_calendar": {
        "name": "Google Calendar",
        "auth_kind": "oauth2_token",
        "scopes": ["https://www.googleapis.com/auth/calendar"],
        "tools": {
            "google_calendar_list_visit_events": "read",
            "google_calendar_find_visit_slots": "read",
            "google_calendar_create_visit_event": "write",
            "google_calendar_update_visit_event": "write",
            "google_calendar_cancel_visit_event": "write",
        },
    },
    "apollo": {
        "name": "Apollo",
        "auth_kind": "api_key",
        "scopes": [],
        "tools": {
            "apollo_people_search": "read",
            "apollo_company_search": "read",
        },
    },
    "hunter": {
        "name": "Hunter.io",
        "auth_kind": "api_key",
        "scopes": [],
        "tools": {
            "hunter_email_finder": "read",
            "hunter_email_verifier": "read",
        },
    },
    "serper": {
        "name": "Serper",
        "auth_kind": "api_key",
        "scopes": [],
        "tools": {
            "serper_search": "read",
            "serper_places": "read",
            "serper_locality_keywords": "read",
        },
    },
    "firecrawl": {
        "name": "Firecrawl",
        "auth_kind": "api_key",
        "scopes": [],
        "tools": {"firecrawl_scrape": "read", "firecrawl_search": "read"},
    },
    "tavily": {
        "name": "Tavily",
        "auth_kind": "api_key",
        "scopes": [],
        "tools": {"tavily_search": "read"},
    },
    "exa": {
        "name": "Exa",
        "auth_kind": "api_key",
        "scopes": [],
        "tools": {"exa_search": "read"},
    },
    "ninety_nine_acres": {
        "name": "99acres lead webhook",
        "auth_kind": "webhook_token",
        "scopes": [],
        "tools": {"ninety_nine_acres_ingest_lead": "write"},
    },
    "magicbricks": {
        "name": "MagicBricks lead webhook",
        "auth_kind": "webhook_token",
        "scopes": [],
        "tools": {"magicbricks_ingest_lead": "write"},
    },
    "housing_com": {
        "name": "Housing.com lead webhook",
        "auth_kind": "webhook_token",
        "scopes": [],
        "tools": {"housing_com_ingest_lead": "write"},
    },
    "nobroker": {
        "name": "NoBroker lead webhook",
        "auth_kind": "webhook_token",
        "scopes": [],
        "tools": {"nobroker_ingest_lead": "write"},
    },
    "meta_graph": {
        "name": "Meta Graph",
        "auth_kind": "oauth2_token",
        "scopes": ["pages_manage_posts", "pages_read_engagement"],
        "tools": {"meta_graph_publish_page_post": "write"},
    },
    "instagram_graph": {
        "name": "Instagram Graph",
        "auth_kind": "oauth2_token",
        "scopes": [
            "instagram_basic",
            "instagram_content_publish",
            "pages_read_engagement",
            "pages_show_list",
        ],
        "tools": {
            "instagram_graph_create_media": "write",
            "instagram_graph_create_carousel": "write",
            "instagram_graph_get_media_status": "read",
            "instagram_graph_publish_media": "write",
            "instagram_graph_get_publishing_limit": "read",
        },
    },
    "linkedin": {
        "name": "LinkedIn",
        "auth_kind": "oauth2_token",
        "scopes": ["w_member_social", "w_organization_social"],
        "tools": {
            "linkedin_create_post": "write",
            "linkedin_create_article_post": "write",
        },
    },
    "youtube_data": {
        "name": "YouTube Data",
        "auth_kind": "oauth2_token",
        "scopes": ["https://www.googleapis.com/auth/youtube.upload"],
        "tools": {"youtube_data_init_upload": "write"},
    },
    "buffer": {
        "name": "Buffer",
        "auth_kind": "oauth2_token",
        "scopes": [],
        "tools": {
            "buffer_create_update": "write",
            "buffer_list_organizations": "read",
            "buffer_list_channels": "read",
        },
    },
    "heygen": {
        "name": "HeyGen",
        "auth_kind": "api_key",
        "scopes": [],
        "tools": {"heygen_create_avatar_video": "paid"},
    },
    "meta_lead_ads": {
        "name": "Meta lead ads",
        "auth_kind": "oauth2_token",
        "scopes": ["leads_retrieval"],
        "tools": {
            "meta_lead_ads_verify_webhook": "read",
            "meta_lead_ads_parse_webhook": "read",
            "meta_lead_ads_ingest_delivery": "write",
            "meta_lead_ads_get_lead": "read",
        },
    },
    "google_ads": {
        "name": "Google Ads",
        "auth_kind": "oauth2_token",
        "scopes": ["https://www.googleapis.com/auth/datamanager"],
        "tools": {
            "google_ads_ingest_lead_form": "write",
            "google_ads_ingest_lead_conversion": "write",
        },
    },
    "salesforce": {
        "name": "Salesforce",
        "auth_kind": "oauth2_token",
        "scopes": ["api", "refresh_token"],
        "tools": {
            "salesforce_create_lead": "write",
            "salesforce_update_lead": "write",
            "salesforce_find_leads": "read",
            "salesforce_update_lead_stage": "write",
            "salesforce_list_lead_stages": "read",
        },
    },
    "leadsquared": {
        "name": "LeadSquared",
        "auth_kind": "api_key",
        "scopes": [],
        "tools": {
            "leadsquared_create_lead": "write",
            "leadsquared_update_lead": "write",
            "leadsquared_get_lead": "read",
            "leadsquared_update_lead_stage": "write",
        },
    },
    "msg91": {
        "name": "MSG91",
        "auth_kind": "api_key",
        "scopes": [],
        "tools": {
            "msg91_send_flow_sms": "paid",
            "msg91_add_dlt_template": "write",
        },
    },
    "leegality": {
        "name": "Leegality",
        "auth_kind": "api_key",
        "scopes": [],
        "tools": {
            "leegality_create_sign_request": "paid",
            "leegality_get_document_status": "read",
        },
    },
    "twilio_sms": {
        "name": "Twilio Programmable Messaging",
        "auth_kind": "basic_auth",
        "scopes": [],
        "tools": {
            "twilio_sms_send_message": "paid",
            "twilio_sms_get_message": "read",
        },
    },
    "sendgrid_inbound": {
        "name": "SendGrid Inbound Parse",
        "auth_kind": "webhook_token",
        "scopes": [],
        "tools": {"sendgrid_inbound_parse": "read"},
    },
    "slack": {
        "name": "Slack",
        "auth_kind": "bearer_token",
        "scopes": ["chat:write", "channels:read"],
        "tools": {
            "slack_post_message": "write",
            "slack_list_channels": "read",
        },
    },
    "google_business": {
        "name": "Google Business Profile",
        "auth_kind": "oauth2_token",
        "scopes": ["https://www.googleapis.com/auth/business.manage"],
        "tools": {
            "google_business_list_reviews": "read",
            "google_business_get_review": "read",
            "google_business_reply_to_review": "write",
            "google_business_delete_reply": "write",
        },
    },
    "cashfree": {
        "name": "Cashfree",
        "auth_kind": "api_key",
        "scopes": [],
        "tools": {
            "cashfree_create_payment_link": "paid",
        },
    },
    "payu": {
        "name": "PayU",
        "auth_kind": "oauth2_token",
        "scopes": ["create_payment_links"],
        "tools": {
            "payu_create_payment_link": "paid",
        },
    },
    "interakt": {
        "name": "Interakt",
        "auth_kind": "api_key",
        "scopes": [],
        "tools": {
            "interakt_send_template": "paid",
        },
    },
    "gupshup": {
        "name": "Gupshup",
        "auth_kind": "api_key",
        "scopes": [],
        "tools": {
            "gupshup_send_template": "paid",
        },
    },
    "digio": {
        "name": "Digio",
        "auth_kind": "basic_auth",
        "scopes": [],
        "tools": {
            "digio_create_esign_request": "paid",
        },
    },
}


def _rank(approval_class: str) -> int:
    return APPROVAL_CLASSES.index(approval_class)


def highest_approval_class(classes: list[str] | tuple[str, ...]) -> str:
    """Return the most restrictive approval class in a set of tool classes."""
    if not classes:
        raise ValueError("an adapter must publish at least one tool")
    unknown = [item for item in classes if item not in APPROVAL_CLASSES]
    if unknown:
        raise ValueError(f"unknown approval class: {unknown[0]}")
    return max(classes, key=_rank)


def build_manifest(adapter: Adapter) -> dict[str, Any]:
    """Build the manifest for one adapter from its declaration and its tools."""
    declared = _DECLARED.get(adapter.key)
    if declared is None:
        raise KeyError(f"no manifest declaration for adapter {adapter.key!r}")
    classes: dict[str, str] = dict(declared["tools"])
    tools = adapter.tools()
    published = [tool["name"] for tool in tools]
    if sorted(published) != sorted(classes):
        raise ValueError(
            f"{adapter.key}: declared tools do not match the adapter's tools"
        )
    entries = [
        {
            "name": tool["name"],
            "description": tool["description"],
            "approval_class": classes[tool["name"]],
            "input_schema": tool["input_schema"],
        }
        for tool in tools
    ]
    return {
        "schema_version": SCHEMA_VERSION,
        "key": adapter.key,
        "name": declared["name"],
        "department": adapter.department,
        "base_url": adapter.base_url,
        "auth": {
            "kind": declared["auth_kind"],
            "env": list(adapter.auth),
            "scopes": list(declared["scopes"]),
        },
        "approval_class": highest_approval_class([classes[name] for name in published]),
        "tools": entries,
    }


def all_manifests() -> list[dict[str, Any]]:
    """Return every registered adapter's manifest, in registry order."""
    return [build_manifest(adapter) for adapter in ALL_ADAPTERS]


def adapter_manifest(key: str) -> dict[str, Any] | None:
    """Return one adapter's manifest by exact key, or None."""
    adapter = get_adapter(key)
    return None if adapter is None else build_manifest(adapter)


def validate_manifest(manifest: Any, schema: dict[str, Any] | None = None) -> list[str]:
    """Validate a manifest against MANIFEST_SCHEMA and return every problem found.

    This is a small validator for the JSON Schema subset the manifest schema
    uses, so the check needs no extra dependency. An empty list means the
    manifest is valid.
    """
    problems: list[str] = []
    _validate(manifest, MANIFEST_SCHEMA if schema is None else schema, "", problems)
    return problems


def _validate(value: Any, schema: dict[str, Any], path: str, problems: list[str]) -> None:
    where = path or "<manifest>"
    expected = schema.get("type")
    if expected is not None and not _matches_type(value, expected):
        problems.append(f"{where}: expected {expected}")
        return
    if "enum" in schema and value not in schema["enum"]:
        problems.append(f"{where}: {value!r} is not one of {schema['enum']}")
    if "const" in schema and value != schema["const"]:
        problems.append(f"{where}: expected {schema['const']!r}")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            problems.append(f"{where}: shorter than {schema['minLength']}")
        pattern = schema.get("pattern")
        if pattern is not None and not re.search(pattern, value):
            problems.append(f"{where}: does not match {pattern}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            problems.append(f"{where}: fewer than {schema['minItems']} item(s)")
        items = schema.get("items")
        if items is not None:
            for index, item in enumerate(value):
                _validate(item, items, f"{where}[{index}]", problems)
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for name in schema.get("required", ()):
            if name not in value:
                problems.append(f"{where}: missing required field {name!r}")
        if schema.get("additionalProperties") is False:
            extra = sorted(set(value) - set(properties))
            for name in extra:
                problems.append(f"{where}: unexpected field {name!r}")
        for name, subschema in properties.items():
            if name in value:
                _validate(value[name], subschema, f"{where}.{name}", problems)


def _matches_type(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    return False
