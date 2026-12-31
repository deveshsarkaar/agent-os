"""Google Ads lead intake: lead-form webhook import, and offline conversions.

Two directions:

* ``google_ads_ingest_lead_form`` reads a lead-form webhook delivery. Google posts
  the lead as JSON with a ``google_key`` the advertiser configured on the form, and
  asks handlers to dedupe on ``lead_id`` and to ignore fields they do not know.
  Nothing is sent to Google for this: it is inbound only.
* ``google_ads_ingest_lead_conversion`` sends a lead back as a conversion. Google Ads
  no longer accepts new offline conversion or enhanced-conversions-for-leads
  integrations through ConversionUploadService.UploadClickConversions; since
  2026-06-15 those must ingest events through the Data Manager API
  (datamanager.googleapis.com), so the access token needs the
  https://www.googleapis.com/auth/datamanager scope.
"""

import hmac
import re
from typing import Any

from ._portals import (
    dedupe_key,
    normalize_email,
    normalize_phone,
    parse_budget,
    parse_received_at,
)
from .base import Adapter, AdapterResult, IntegrationError, NotConfigured

_ACCOUNT = re.compile(r"^[0-9]{10}$")
_ACTION = re.compile(r"^[0-9]{1,20}$")
_HASH = re.compile(r"^[A-Fa-f0-9]{64}$")
_TIMESTAMP = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?(?:Z|[+-][0-9]{2}:[0-9]{2})$"
)
_CURRENCY = re.compile(r"^[A-Z]{3}$")
_CLICK_IDENTIFIERS = ("gclid", "gbraid", "wbraid")
_USER_IDENTIFIERS = ("hashed_email", "hashed_phone")
_EVENT_SOURCES = ("WEB", "APP", "IN_STORE", "PHONE", "MESSAGE", "OTHER")

_LEAD_FORM_KEY_ENV = "GOOGLE_ADS_LEAD_FORM_KEY"
_LEAD_ID = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
_IDENTIFIER = re.compile(r"^[0-9]{1,20}$")

# Google's own column ids, mapped onto the canonical lead the portal webhooks use.
# A column id this table does not know is kept in extra_columns rather than
# dropped, and an unknown top-level field is ignored, as Google asks.
_COLUMNS = {
    "FULL_NAME": "name",
    "FIRST_NAME": "first_name",
    "LAST_NAME": "last_name",
    "EMAIL": "email",
    "WORK_EMAIL": "email",
    "PHONE_NUMBER": "phone",
    "WORK_PHONE": "phone",
    "COMPANY_NAME": "company",
    "JOB_TITLE": "job_title",
    "STREET_ADDRESS": "address",
    "CITY": "city",
    "REGION": "region",
    "POSTAL_CODE": "postal_code",
    "COUNTRY": "country",
    "PROPERTY_TYPE": "property_type",
    "PROPERTY_COMMUNITY": "property_ref",
    "PRICE_RANGE": "budget",
    "NUMBER_OF_BEDROOMS": "configuration",
    "PURCHASE_TIMELINE": "purchase_timeline",
    "REALTOR_HELP_GOAL": "requirement",
}

_SEEN_LEADS: Any = None


def _lead_guard() -> Any:
    """Lead IDs already delivered, so a resent lead form is not counted twice.

    ``ReplayGuard`` is imported at call time: ``webhook_security`` imports this
    package's ``base`` module, so a module-level import here would close an
    import cycle whenever ``webhook_security`` is imported first.
    """
    global _SEEN_LEADS
    if _SEEN_LEADS is None:
        from ..webhook_security import ReplayGuard

        _SEEN_LEADS = ReplayGuard(ttl_seconds=30 * 24 * 3600, max_entries=20000)
    return _SEEN_LEADS


def _clean(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    return text[:500] or None


def _identifier(value: object) -> str | None:
    """Read one Google int64 id that may arrive as a number or a string."""
    if isinstance(value, bool) or value is None:
        return None
    text = str(value).strip()
    return text if _IDENTIFIER.fullmatch(text) else None


def _joined_name(first: object, last: object) -> str | None:
    parts = [
        part.strip() for part in (first, last)
        if isinstance(part, str) and part.strip()
    ]
    return " ".join(parts)[:500] or None


class GoogleAdsAdapter(Adapter):
    key = "google_ads"
    department = "lead_research"
    auth = ("GOOGLE_ADS_ACCESS_TOKEN",)
    base_url = "https://datamanager.googleapis.com"

    def tools(self) -> list[dict]:
        return [{
            "name": "google_ads_ingest_lead_form",
            "description": (
                "Verify and map one lead-form webhook delivery from Google Ads: checks "
                "google_key against GOOGLE_ADS_LEAD_FORM_KEY, reads user_column_data by "
                "column_id and flags a lead_id already delivered. Unknown fields are "
                "ignored, as Google asks. Sends no request."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "google_key": {
                        "type": "string",
                        "minLength": 1,
                        "description": (
                            "The google_key Google posts with the lead; must match the "
                            "key configured on the form."
                        ),
                    },
                    "payload": {
                        "type": "object",
                        "description": "The JSON body Google posted for this lead.",
                    },
                    "received_at": {
                        "type": "string",
                        "description": (
                            "Delivery time as ISO 8601. Defaults to lead_submit_time, "
                            "then to now (UTC)."
                        ),
                    },
                },
                "required": ["google_key", "payload"],
                "additionalProperties": False,
            },
        }, {
            "name": "google_ads_ingest_lead_conversion",
            "description": (
                "Send one lead conversion to a Google Ads conversion action through the Data Manager API. "
                "Needs a click identifier or a hashed user identifier; the conversion action must accept "
                "uploaded clicks. Use validate_only to dry-run the request."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "operating_account_id": {"type": "string", "pattern": "^[0-9]{10}$"},
                    "login_account_id": {"type": "string", "pattern": "^[0-9]{10}$"},
                    "conversion_action_id": {"type": "string", "pattern": "^[0-9]{1,20}$"},
                    "event_timestamp": {"type": "string"},
                    "transaction_id": {"type": "string", "maxLength": 200},
                    "gclid": {"type": "string", "minLength": 1},
                    "gbraid": {"type": "string", "minLength": 1},
                    "wbraid": {"type": "string", "minLength": 1},
                    "hashed_email": {"type": "string", "pattern": "^[A-Fa-f0-9]{64}$"},
                    "hashed_phone": {"type": "string", "pattern": "^[A-Fa-f0-9]{64}$"},
                    "conversion_value": {"type": "number", "minimum": 0},
                    "currency": {"type": "string", "pattern": "^[A-Z]{3}$"},
                    "event_source": {"type": "string", "enum": list(_EVENT_SOURCES)},
                    "validate_only": {"type": "boolean", "default": False},
                },
                "required": ["operating_account_id", "conversion_action_id", "event_timestamp"],
                "anyOf": [
                    {"required": ["gclid"]}, {"required": ["gbraid"]}, {"required": ["wbraid"]},
                    {"required": ["hashed_email"]}, {"required": ["hashed_phone"]},
                ],
                "additionalProperties": False,
            },
        }]

    def _identifier(self, params: dict, name: str, pattern: re.Pattern | None = None) -> str:
        value = params[name]
        if not isinstance(value, str) or not value or value != value.strip():
            raise IntegrationError(f"{self.key}: invalid {name}")
        if pattern is not None and not pattern.fullmatch(value):
            raise IntegrationError(f"{self.key}: invalid {name}")
        if any(character.isspace() or not character.isprintable() for character in value):
            raise IntegrationError(f"{self.key}: invalid {name}")
        return value

    def _event(self, params: dict) -> dict:
        timestamp = params.get("event_timestamp")
        if not isinstance(timestamp, str) or not _TIMESTAMP.fullmatch(timestamp):
            raise IntegrationError(f"{self.key}: event_timestamp must be an RFC 3339 timestamp with an offset")
        identifiers = {name: self._identifier(params, name) for name in _CLICK_IDENTIFIERS if name in params}
        user_identifiers = [
            {name: self._identifier(params, name, _HASH)} for name in _USER_IDENTIFIERS if name in params
        ]
        if not identifiers and not user_identifiers:
            raise IntegrationError(f"{self.key}: a click or hashed user identifier is required")
        event_source = params.get("event_source", "WEB")
        if event_source not in _EVENT_SOURCES:
            raise IntegrationError(f"{self.key}: invalid event_source")
        event: dict = {"eventTimestamp": timestamp, "eventSource": event_source}
        if identifiers:
            event["adIdentifiers"] = identifiers
        if user_identifiers:
            event["userData"] = {"userIdentifiers": user_identifiers}
        if "transaction_id" in params:
            transaction_id = params["transaction_id"]
            if not isinstance(transaction_id, str) or not transaction_id.strip() or len(transaction_id) > 200:
                raise IntegrationError(f"{self.key}: invalid transaction_id")
            event["transactionId"] = transaction_id
        if "conversion_value" in params:
            value = params["conversion_value"]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
                raise IntegrationError(f"{self.key}: invalid conversion_value")
            currency = params.get("currency")
            if not isinstance(currency, str) or not _CURRENCY.fullmatch(currency):
                raise IntegrationError(f"{self.key}: conversion_value needs an ISO 4217 currency")
            event["conversionValue"] = float(value)
            event["currency"] = currency
        elif "currency" in params:
            raise IntegrationError(f"{self.key}: currency needs a conversion_value")
        return event

    def _lead_form(self, action: str, params: dict) -> AdapterResult:
        """Check the form key, map the columns and flag a repeated lead."""
        key = params.get("google_key")
        if not isinstance(key, str) or not key.strip():
            raise IntegrationError(f"{self.key}: google_key is required")
        expected = self._lead_form_key()
        if not hmac.compare_digest(key.strip().encode(), expected.encode()):
            raise IntegrationError(f"{self.key}: invalid google_key")
        payload = params.get("payload")
        if not isinstance(payload, dict):
            raise IntegrationError(f"{self.key}: payload must be an object")
        lead = self._lead_form_record(payload, params.get("received_at"))
        lead["duplicate"] = not _lead_guard().accept(lead["dedupe_key"])
        return self.result(action, lead["dedupe_key"], lead)

    def _lead_form_key(self) -> str:
        try:
            return self.secret(_LEAD_FORM_KEY_ENV)
        except NotConfigured:
            raise NotConfigured(
                f"{self.key}: {_LEAD_FORM_KEY_ENV} is not configured"
            ) from None

    def _columns(self, payload: dict) -> tuple[dict[str, str], dict[str, str]]:
        """Split Google's user_column_data into known fields and extra columns."""
        data = payload.get("user_column_data")
        if data is None:
            return ({}, {})
        if not isinstance(data, list):
            raise IntegrationError(f"{self.key}: invalid user_column_data")
        values: dict[str, str] = {}
        extra: dict[str, str] = {}
        for item in data:
            if not isinstance(item, dict):
                raise IntegrationError(f"{self.key}: invalid user_column_data")
            column = item.get("column_id")
            value = item.get("string_value")
            if not isinstance(column, str) or not column.strip():
                raise IntegrationError(f"{self.key}: invalid user_column_data")
            if not isinstance(value, str):
                raise IntegrationError(f"{self.key}: invalid user_column_data")
            field = _COLUMNS.get(column.strip().upper())
            if field is None:
                extra[column.strip()[:64]] = value.strip()[:500]
                continue
            values.setdefault(field, value)
        return (values, extra)

    def _lead_form_record(self, payload: dict, received_at: object) -> dict:
        values, extra = self._columns(payload)
        lead_id = payload.get("lead_id")
        external = (
            lead_id.strip()
            if isinstance(lead_id, str) and _LEAD_ID.fullmatch(lead_id.strip())
            else None
        )
        phone = normalize_phone(values.get("phone"))
        email = normalize_email(values.get("email"))
        if phone is None and email is None and external is None:
            raise IntegrationError(f"{self.key}: payload has no contactable lead")
        budget_min, budget_max = parse_budget(values.get("budget"))
        property_ref = _clean(values.get("property_ref"))
        key, basis = dedupe_key("Google Ads", phone, email, external, property_ref)
        is_test = payload.get("is_test")
        return {
            "source": "Google Ads",
            "external_lead_id": external,
            "name": _clean(values.get("name"))
            or _joined_name(values.get("first_name"), values.get("last_name")),
            "phone": phone,
            "email": email,
            "property_ref": property_ref,
            "property_type": _clean(values.get("property_type")),
            "configuration": _clean(values.get("configuration")),
            "locality": _clean(values.get("address")),
            "city": _clean(values.get("city")),
            "budget_min": budget_min,
            "budget_max": budget_max,
            "message": _clean(values.get("requirement"))
            or _clean(values.get("purchase_timeline")),
            "received_at": parse_received_at(
                payload.get("lead_submit_time"), received_at
            ),
            "dedupe_key": key,
            "dedupe_basis": basis,
            "is_test": is_test if isinstance(is_test, bool) else False,
            "gcl_id": _clean(payload.get("gcl_id")),
            "form_id": _identifier(payload.get("form_id")),
            "campaign_id": _identifier(payload.get("campaign_id")),
            "adgroup_id": _identifier(payload.get("adgroup_id")),
            "creative_id": _identifier(payload.get("creative_id")),
            "asset_group_id": _identifier(payload.get("asset_group_id")),
            "lead_source": _clean(payload.get("lead_source")),
            "lead_stage": _clean(payload.get("lead_stage")),
            "extra_columns": extra,
        }

    def _execute(self, action: str, params: dict) -> AdapterResult:
        if action == "google_ads_ingest_lead_form":
            return self._lead_form(action, params)
        operating = params.get("operating_account_id")
        action_id = params.get("conversion_action_id")
        login = params.get("login_account_id", operating)
        if not isinstance(operating, str) or not _ACCOUNT.fullmatch(operating):
            raise IntegrationError(f"{self.key}: invalid operating_account_id")
        if not isinstance(login, str) or not _ACCOUNT.fullmatch(login):
            raise IntegrationError(f"{self.key}: invalid login_account_id")
        if not isinstance(action_id, str) or not _ACTION.fullmatch(action_id):
            raise IntegrationError(f"{self.key}: invalid conversion_action_id")
        validate_only = params.get("validate_only", False)
        if type(validate_only) is not bool:
            raise IntegrationError(f"{self.key}: invalid validate_only")
        body = {
            "destinations": [{
                "operatingAccount": {"accountType": "GOOGLE_ADS", "accountId": operating},
                "loginAccount": {"accountType": "GOOGLE_ADS", "accountId": login},
                "productDestinationId": action_id,
            }],
            "encoding": "HEX",
            "events": [self._event(params)],
            "validateOnly": validate_only,
        }
        response = self.call(
            "POST", "/v1/events:ingest",
            headers={"Authorization": f"Bearer {self.secret(self.auth[0])}"}, json=body,
        )
        raw = self.json(response)
        reference = raw.get("requestId")
        if raw.get("error") or not isinstance(reference, str) or not reference.strip():
            raise IntegrationError(f"{self.key}: provider did not confirm the conversion request")
        return self.result(action, reference, raw)


ADAPTER = GoogleAdsAdapter()
