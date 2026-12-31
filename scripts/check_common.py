"""Live smoke checks for the provider adapters (ticket T6).

One script per adapter: ``scripts/check_<adapter>.py``. Each of those files is a
three-line entry point; the behaviour lives here, so a check cannot drift from
its siblings.

What one check does, in order:

1. Reads the adapter's own credential environment variables. When any is
   missing it prints ``SKIP <key>: missing <VARS>`` and exits 0. A missing key is
   not a failure: someone holding only some provider keys can still run the set.
2. Otherwise makes one real call through the shipped adapter itself, so the
   check exercises the request code the platform will use, not a copy of it:

   ``read``   a read-only tool: returns provider data, changes nothing and does
              not send a message. Search providers bill a search against their
              plan's quota, which is why this mode is documented per adapter.
   ``local``  a tool that parses locally and sends nothing, for webhook
              receivers that have no callable provider endpoint.
   ``write``  an adapter with no read-only tool. Nothing runs unless
              ``CHECK_ALLOW_WRITE=1`` is set, because its only real call creates
              provider state or spends money; the required identifiers then come
              from the ``CHECK_*`` variables named in its spec.

3. Prints exactly one result line: ``OK <key>: <tool> -> <reference>`` or
   ``FAIL <key>: <reason>``, and exits 1 on failure.

No credential, request URL or payload is ever printed: the values of the
adapter's configured credential variables are redacted from every line this
module prints, and the adapters themselves already report a provider failure by
status code only.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

READ = "read"
LOCAL = "local"
WRITE = "write"
MODES = (READ, LOCAL, WRITE)

_PORTAL_PAYLOAD = {
    "name": "Instinct smoke check",
    "phone": "9876543210",
    "email": "smoke-check@example.test",
    "lead_id": "instinct-smoke-1",
    "property": "Smoke Check Residency",
    "city": "Bengaluru",
    "budget": "50 lakh",
    "message": "Local webhook mapping check",
}
_META_LEADGEN_PAYLOAD = {
    "object": "page",
    "entry": [{
        "changes": [{
            "field": "leadgen",
            "value": {"leadgen_id": "1234567890", "page_id": "987654321", "form_id": "1122334455"},
        }],
    }],
}


@dataclass(frozen=True)
class Spec:
    """How one adapter is checked live.

    ``params`` values are resolved before the call:

    * ``"$CHECK_NAME"``      read the named environment variable, and skip when
                             it is unset;
    * ``{"auth": 0}``        use the value of the adapter's first credential
                             variable, for a webhook token the tool must verify;
    * ``{"iso_utc_hours": n}`` an ISO 8601 UTC timestamp n hours from now;
    * anything else          used as the literal value.
    """

    tool: str
    params: dict[str, Any] = field(default_factory=dict)
    mode: str = READ
    note: str = ""


SPECS: dict[str, Spec] = {
    # calling
    "twilio_voice": Spec(
        "twilio_voice_create_call",
        {"from_number": "$CHECK_FROM_NUMBER", "to_number": "$CHECK_TO_NUMBER",
         "message": "Instinct smoke check"},
        WRITE, "places a real call and is billed per minute",
    ),
    "twilio_sms": Spec(
        "twilio_sms_get_message",
        {"message_sid": "$CHECK_TWILIO_MESSAGE_SID"},
        READ, "reads one existing message; sending is not part of the check",
    ),
    "exotel": Spec("exotel_get_call", {"call_sid": "$CHECK_EXOTEL_CALL_SID"}),
    "vapi": Spec("vapi_list_calls", {"limit": 1}),
    "retell": Spec(
        "retell_create_phone_call",
        {"from_number": "$CHECK_FROM_NUMBER", "to_number": "$CHECK_TO_NUMBER"},
        WRITE, "places a real call and is billed per minute",
    ),
    "plivo": Spec(
        "plivo_create_call",
        {"from_number": "$CHECK_FROM_NUMBER", "to_number": "$CHECK_TO_NUMBER",
         "answer_url": "$CHECK_ANSWER_URL"},
        WRITE, "places a real call and is billed per minute",
    ),
    "knowlarity": Spec(
        "knowlarity_make_call",
        {"k_number": "$CHECK_KNOWLARITY_K_NUMBER", "agent_number": "$CHECK_FROM_NUMBER",
         "customer_number": "$CHECK_TO_NUMBER", "caller_id": "$CHECK_CALLER_ID",
         "country_code": "+91"},
        WRITE, "places a real call and is billed per minute",
    ),
    # outreach
    "resend": Spec(
        "resend_send_email",
        {"from_email": "$CHECK_FROM_EMAIL", "to_email": "$CHECK_TO_EMAIL",
         "subject": "Instinct smoke check", "text": "Instinct adapter smoke check."},
        WRITE, "sends a real email",
    ),
    "sendgrid": Spec(
        "sendgrid_send_email",
        {"from_email": "$CHECK_FROM_EMAIL", "to_email": "$CHECK_TO_EMAIL",
         "subject": "Instinct smoke check", "text": "Instinct adapter smoke check."},
        WRITE, "sends a real email",
    ),
    "sendgrid_inbound": Spec(
        "sendgrid_inbound_parse",
        {"token": {"auth": 0}, "from_email": "smoke-check@example.test",
         "to": "leads@example.test", "subject": "Instinct smoke check",
         "text": "Local inbound parse check."},
        LOCAL, "verifies the delivery token and parses a sample delivery",
    ),
    "brevo": Spec(
        "brevo_send_email",
        {"from_email": "$CHECK_FROM_EMAIL", "to_email": "$CHECK_TO_EMAIL",
         "subject": "Instinct smoke check", "text": "Instinct adapter smoke check."},
        WRITE, "sends a real email",
    ),
    "telegram": Spec(
        "telegram_send_message",
        {"chat_id": "$CHECK_TELEGRAM_CHAT_ID", "text": "Instinct adapter smoke check."},
        WRITE, "sends a real message to the chat",
    ),
    "whatsapp_cloud": Spec(
        "whatsapp_cloud_send_text",
        {"to": "$CHECK_TO_NUMBER", "text": "Instinct adapter smoke check."},
        WRITE, "sends a real WhatsApp message and is billed per conversation",
    ),
    "wabridge": Spec(
        "wabridge_send_text",
        {"to": "$CHECK_TO_NUMBER", "text": "Instinct adapter smoke check."},
        WRITE, "sends a real WhatsApp message from the paired device",
    ),
    "slack": Spec("slack_list_channels", {"limit": 1}),
    # sales
    "hubspot": Spec("hubspot_find_deal", {"query": "instinct smoke check", "limit": 1}),
    "zoho_crm": Spec("zoho_crm_list_deal_stages", {}),
    "pipedrive": Spec(
        "pipedrive_create_person",
        {"name": "Instinct smoke check", "email": "$CHECK_TO_EMAIL"},
        WRITE, "creates a real person record",
    ),
    "razorpay": Spec(
        "razorpay_create_payment_link",
        {"amount": 100, "currency": "INR", "description": "Instinct smoke check"},
        WRITE, "creates a real, payable payment link",
    ),
    "stripe": Spec(
        "stripe_create_payment_link",
        {"line_items": [{"price_id": "$CHECK_STRIPE_PRICE_ID", "quantity": 1}]},
        WRITE, "creates a real, payable payment link",
    ),
    "google_calendar": Spec(
        "google_calendar_find_visit_slots",
        {"time_min": {"iso_utc_hours": 0}, "time_max": {"iso_utc_hours": 24}, "max_slots": 1},
    ),
    # lead research
    "apollo": Spec("apollo_people_search", {"per_page": 1}),
    "hunter": Spec(
        "hunter_email_finder",
        {"domain": "$CHECK_DOMAIN", "first_name": "$CHECK_FIRST_NAME",
         "last_name": "$CHECK_LAST_NAME"},
    ),
    "serper": Spec("serper_search", {"query": "real estate lead automation", "country": "in"}),
    "firecrawl": Spec("firecrawl_scrape", {"url": "https://example.com"}),
    "tavily": Spec("tavily_search", {"query": "real estate lead automation", "max_results": 1}),
    "exa": Spec("exa_search", {"query": "real estate lead automation", "num_results": 1}),
    "ninety_nine_acres": Spec(
        "ninety_nine_acres_ingest_lead",
        {"token": {"auth": 0}, "payload": _PORTAL_PAYLOAD},
        LOCAL, "verifies the delivery token and maps a sample lead",
    ),
    "magicbricks": Spec(
        "magicbricks_ingest_lead",
        {"token": {"auth": 0}, "payload": _PORTAL_PAYLOAD},
        LOCAL, "verifies the delivery token and maps a sample lead",
    ),
    "housing_com": Spec(
        "housing_com_ingest_lead",
        {"token": {"auth": 0}, "payload": _PORTAL_PAYLOAD},
        LOCAL, "verifies the delivery token and maps a sample lead",
    ),
    "meta_lead_ads": Spec(
        "meta_lead_ads_parse_webhook",
        {"payload": _META_LEADGEN_PAYLOAD},
        LOCAL, "parses a sample leadgen payload",
    ),
    "google_ads": Spec(
        "google_ads_ingest_lead_conversion",
        {"operating_account_id": "$CHECK_GOOGLE_ADS_ACCOUNT_ID",
         "conversion_action_id": "$CHECK_GOOGLE_ADS_CONVERSION_ACTION_ID",
         "event_timestamp": {"iso_utc_hours": 0},
         "gclid": "$CHECK_GCLID", "validate_only": True},
        READ, "provider dry run: validate_only sends nothing into the account",
    ),
    # sales
    "salesforce": Spec(
        "salesforce_find_leads", {"email": "$CHECK_SALESFORCE_LEAD_EMAIL", "limit": 1},
    ),
    "leadsquared": Spec("leadsquared_get_lead", {"lead_id": "$CHECK_LEADSQUARED_LEAD_ID"}),
    "leegality": Spec(
        "leegality_get_document_status", {"document_id": "$CHECK_LEEGALITY_DOCUMENT_ID"},
    ),
    "msg91": Spec(
        "msg91_send_flow_sms",
        {"template_id": "$CHECK_MSG91_TEMPLATE_ID",
         "recipients": [{"mobile": "$CHECK_MSG91_MOBILE"}]},
        WRITE, "sends a real, billed SMS from a DLT-approved template",
    ),
    # sales: the real-estate CRM and payment adapters added with the merged branches
    "freshsales": Spec("freshsales_list_deal_stages", {}),
    "zoho_bigin": Spec("zoho_bigin_list_pipeline_stages", {}),
    "cashfree": Spec(
        "cashfree_create_payment_link",
        {"amount": 100, "currency": "INR", "purpose": "Instinct smoke check"},
        WRITE, "creates a real, payable payment link",
    ),
    "payu": Spec(
        "payu_create_payment_link",
        {"amount": 100, "description": "Instinct smoke check",
         "invoice_number": "$CHECK_PAYU_INVOICE_NUMBER", "currency": "INR"},
        WRITE, "creates a real, payable payment link",
    ),
    "digio": Spec(
        "digio_create_esign_request",
        {"file_name": "$CHECK_DIGIO_FILE_NAME", "file_data": "$CHECK_DIGIO_FILE_DATA",
         "signers": [{"identifier": "$CHECK_DIGIO_SIGNER"}]},
        WRITE, "sends a real document for signature",
    ),
    # lead research: the fourth portal
    "nobroker": Spec(
        "nobroker_ingest_lead",
        {"token": {"auth": 0}, "payload": _PORTAL_PAYLOAD},
        LOCAL, "verifies the delivery token and maps a sample lead",
    ),
    # outreach: the WhatsApp BSP adapters
    "interakt": Spec(
        "interakt_send_template",
        {"country_code": "+91", "phone_number": "$CHECK_TO_NUMBER_DIGITS",
         "template_name": "$CHECK_INTERAKT_TEMPLATE", "language_code": "en"},
        WRITE, "sends a real WhatsApp template message and is billed",
    ),
    "gupshup": Spec(
        "gupshup_send_template",
        {"destination": "$CHECK_TO_NUMBER_DIGITS",
         "template_id": "$CHECK_GUPSHUP_TEMPLATE_ID"},
        WRITE, "sends a real WhatsApp template message and is billed",
    ),
    # content
    "google_business": Spec(
        "google_business_list_reviews",
        {"account_id": "$CHECK_GBP_ACCOUNT_ID", "location_id": "$CHECK_GBP_LOCATION_ID",
         "page_size": 1},
    ),
    "meta_graph": Spec(
        "meta_graph_publish_page_post",
        {"page_id": "$CHECK_META_PAGE_ID", "message": "Instinct adapter smoke check."},
        WRITE, "publishes a real post on the page",
    ),
    "instagram_graph": Spec(
        "instagram_graph_get_media_status", {"creation_id": "$CHECK_IG_CREATION_ID"},
    ),
    "linkedin": Spec(
        "linkedin_create_post",
        {"author_urn": "$CHECK_LINKEDIN_AUTHOR_URN", "text": "Instinct adapter smoke check."},
        WRITE, "publishes a real post",
    ),
    "youtube_data": Spec(
        "youtube_data_init_upload",
        {"title": "Instinct smoke check", "made_for_kids": False,
         "content_length": 1, "content_type": "video/mp4"},
        WRITE, "reserves a real upload session",
    ),
    "buffer": Spec(
        "buffer_create_update",
        {"channel_id": "$CHECK_BUFFER_CHANNEL_ID", "text": "Instinct adapter smoke check.",
         "mode": "addToQueue", "scheduling_type": "automatic"},
        WRITE, "queues a real post on the channel",
    ),
    "heygen": Spec(
        "heygen_create_avatar_video",
        {"avatar_id": "$CHECK_HEYGEN_AVATAR_ID", "voice_id": "$CHECK_HEYGEN_VOICE_ID",
         "script": "Instinct adapter smoke check."},
        WRITE, "renders a real avatar video and spends credits",
    ),
}


class Skip(Exception):
    """The check cannot run yet; the reason names what is missing."""


def adapter_keys() -> list[str]:
    """Every registered adapter key, in registry order."""
    from app.integrations.adapters import ALL_ADAPTERS

    return [adapter.key for adapter in ALL_ADAPTERS]


def adapter_for(key: str):
    from app.integrations.adapters import get_adapter

    adapter = get_adapter(key)
    if adapter is None:
        raise KeyError(f"unknown adapter {key!r}")
    return adapter


def _resolve(value: Any, adapter) -> Any:
    if isinstance(value, str) and value.startswith("$"):
        name = value[1:]
        found = os.getenv(name, "").strip()
        if not found:
            raise Skip(f"set {name}")
        return found
    if isinstance(value, dict):
        if "auth" in value:
            index = value["auth"]
            return os.environ[adapter.auth[index]]
        if "iso_utc_hours" in value:
            moment = datetime.now(timezone.utc) + timedelta(hours=value["iso_utc_hours"])
            return moment.replace(microsecond=0).isoformat().replace("+00:00", "Z")
        return {name: _resolve(item, adapter) for name, item in value.items()}
    if isinstance(value, list):
        return [_resolve(item, adapter) for item in value]
    return value


def _secrets(adapter) -> list[str]:
    values = [os.getenv(name, "").strip() for name in adapter.auth]
    return [value for value in values if value]


def _redact(text: str, secrets: list[str]) -> str:
    for secret in secrets:
        text = text.replace(secret, "***")
    return text


def _missing(adapter) -> list[str]:
    return [name for name in adapter.auth if not os.getenv(name, "").strip()]


def run(key: str) -> tuple[str, str]:
    """Run one check and return ``(status, line)`` without printing anything.

    Status is ``ok``, ``skip`` or ``fail``; the line is what a caller prints.
    """
    adapter = adapter_for(key)
    spec = SPECS.get(key)
    if spec is None:
        return "fail", f"FAIL {key}: no check spec; add one to scripts/check_common.py"
    missing = _missing(adapter)
    if missing:
        return "skip", f"SKIP {key}: missing {', '.join(missing)}"
    secrets = _secrets(adapter)
    if spec.mode == WRITE and os.getenv("CHECK_ALLOW_WRITE", "").strip() != "1":
        return "skip", (
            f"SKIP {key}: no read-only tool ({spec.note}); "
            "set CHECK_ALLOW_WRITE=1 and the CHECK_* identifiers to run it"
        )
    try:
        params = {name: _resolve(value, adapter) for name, value in spec.params.items()}
    except Skip as reason:
        return "skip", f"SKIP {key}: {reason}"
    except (IndexError, KeyError):
        return "fail", f"FAIL {key}: check spec references a credential the adapter does not declare"
    try:
        result = adapter.execute(spec.tool, params)
    except Exception as error:  # noqa: BLE001 - one bad provider must not end the run
        reason = _redact(f"{type(error).__name__}: {error}", secrets)
        return "fail", f"FAIL {key}: {reason}"
    reference = result.reference or "-"
    return "ok", f"OK {key}: {spec.tool} -> {reference} ({spec.mode})"


def main(key: str) -> int:
    """Entry point every ``scripts/check_<adapter>.py`` delegates to."""
    status, line = run(key)
    print(line)
    return 1 if status == "fail" else 0
